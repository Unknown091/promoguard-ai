"""Flask backend and REST API for PromoGuard — Agen AI Promo Anti-Boncos."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

from agent import get_model_name, is_gemini_configured, run_agent
from database import get_connection, init_db, seed_database, utc_now_iso
from tools import (
    format_rupiah,
    get_menu_performance,
    simulate_bundle_margin,
    simulate_promo_margin,
)

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

STORE_NAME = "Dapur Geprek & Kopi Nusantara"
DEFAULT_PLATFORM_FEE_PCT = 25.0
DEFAULT_MIN_PROFIT_TARGET = 5000

app = Flask(__name__)

# Initialize schema and seed demo data automatically (works under both Flask dev & Gunicorn)
init_db()
seed_database(force_reset=False)


def _safe_json_loads(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return fallback


def _parse_fee_pct(value: Any, default: float = DEFAULT_PLATFORM_FEE_PCT) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if 0.0 <= parsed < 100.0:
        return parsed
    return default


def _parse_min_profit(value: Any, default: int = DEFAULT_MIN_PROFIT_TARGET) -> int:
    try:
        parsed = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(0, parsed)


def build_state(platform_fee_pct: float = DEFAULT_PLATFORM_FEE_PCT) -> dict[str, Any]:
    """Assemble full frontend state from SQLite."""
    fee_pct = _parse_fee_pct(platform_fee_pct)
    perf = get_menu_performance(platform_fee_pct=fee_pct)
    menus = perf.get("menus", []) if perf.get("ok") else []
    menu_name_map = {m["id"]: m["name"] for m in menus}

    with get_connection() as conn:
        bundle_rows = conn.execute("SELECT * FROM bundles ORDER BY id DESC").fetchall()
        pending_rows = conn.execute(
            "SELECT * FROM pending_actions WHERE status = 'PENDING' ORDER BY id DESC"
        ).fetchall()
        log_rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC").fetchall()

    active_bundles: list[dict[str, Any]] = []
    for row in bundle_rows:
        item = dict(row)
        menu_ids = _safe_json_loads(item.get("menu_ids_json"), [])
        item["menu_ids"] = menu_ids
        item["menu_names"] = [menu_name_map.get(mid, f"Menu #{mid}") for mid in menu_ids]
        active_bundles.append(item)

    pending_actions: list[dict[str, Any]] = []
    for row in pending_rows:
        item = dict(row)
        item["payload"] = _safe_json_loads(item.get("payload_json"), {})
        pending_actions.append(item)

    audit_logs: list[dict[str, Any]] = []
    for row in log_rows:
        item = dict(row)
        item["details"] = _safe_json_loads(item.get("details_json"), {})
        audit_logs.append(item)

    active_discounts_count = sum(1 for m in menus if m["active_discount_pct"] > 0)
    active_bundles_count = sum(1 for b in active_bundles if b.get("status") == "AKTIF")
    summary = perf.get("summary", {})

    return {
        "store_name": STORE_NAME,
        "platform_fee_pct": fee_pct,
        "default_platform_fee_pct": DEFAULT_PLATFORM_FEE_PCT,
        "default_min_profit_target": DEFAULT_MIN_PROFIT_TARGET,
        "gemini_configured": is_gemini_configured(),
        "gemini_model": get_model_name(),
        "menus": menus,
        "active_bundles": active_bundles,
        "pending_actions": pending_actions,
        "audit_logs": audit_logs,
        "kpi": {
            "total_menus": len(menus),
            "active_discounts_count": active_discounts_count,
            "active_bundles_count": active_bundles_count,
            "active_promos_count": active_discounts_count + active_bundles_count,
            "pending_count": len(pending_actions),
            "avg_net_profit": summary.get("avg_net_profit", 0),
            "slow_menus_count": summary.get("sepi_count", 0),
        },
    }


@app.route("/", methods=["GET"])
def index() -> str:
    """Render the PromoGuard single-page dashboard."""
    return render_template("index.html")


@app.route("/api/health", methods=["GET"])
def api_health():
    """Lightweight health check endpoint for container/PaaS platforms."""
    return jsonify({"ok": True, "service": "PromoGuard", "gemini_configured": is_gemini_configured()})


@app.route("/api/state", methods=["GET"])
def api_state():
    """Return full application state, KPI summary, and API configuration status."""
    fee_pct = _parse_fee_pct(request.args.get("platform_fee_pct"), DEFAULT_PLATFORM_FEE_PCT)
    return jsonify(build_state(platform_fee_pct=fee_pct))


@app.route("/api/agent/run", methods=["POST"])
def api_agent_run():
    """Execute the Gemini-powered PromoGuard agent and return trace + updated state."""
    body = request.get_json(silent=True) or {}
    instruction = str(body.get("instruction") or "").strip()
    fee_pct = body.get("platform_fee_pct", DEFAULT_PLATFORM_FEE_PCT)
    min_profit = body.get("min_profit_target", DEFAULT_MIN_PROFIT_TARGET)

    try:
        fee_pct_f = float(fee_pct)
        if not (0.0 <= fee_pct_f < 100.0):
            return (
                jsonify(
                    {
                        "ok": False,
                        "error_code": "INVALID_PARAMETER",
                        "error_message": "Komisi aplikasi harus di antara 0% dan kurang dari 100%.",
                        "final_response": "",
                        "trace": [],
                        "updated_state": build_state(),
                    }
                ),
                400,
            )
    except (TypeError, ValueError):
        return (
            jsonify(
                {
                    "ok": False,
                    "error_code": "INVALID_PARAMETER",
                    "error_message": "Komisi aplikasi harus berupa angka yang valid.",
                    "final_response": "",
                    "trace": [],
                    "updated_state": build_state(),
                }
            ),
            400,
        )

    min_profit_i = _parse_min_profit(min_profit, DEFAULT_MIN_PROFIT_TARGET)
    result = run_agent(
        instruction=instruction,
        platform_fee_pct=fee_pct_f,
        min_profit_target=min_profit_i,
    )
    http_status = int(result.pop("http_status", 200))
    result["updated_state"] = build_state(platform_fee_pct=fee_pct_f)
    return jsonify(result), http_status


@app.route("/api/actions/<int:action_id>/approve", methods=["POST"])
def api_approve_action(action_id: int):
    """Approve (with optional human edit) a pending promo/bundle action and apply it."""
    body = request.get_json(silent=True) or {}
    actor_name = str(body.get("actor_name") or "Pemilik UMKM").strip() or "Pemilik UMKM"

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM pending_actions WHERE id = ?", (action_id,)).fetchone()

    if not row:
        return jsonify({"ok": False, "error": f"Aksi #{action_id} tidak ditemukan."}), 404

    action = dict(row)
    if action["status"] != "PENDING":
        return (
            jsonify(
                {
                    "ok": False,
                    "error": f"Aksi #{action_id} sudah berstatus {action['status']} dan tidak dapat diproses ulang.",
                }
            ),
            409,
        )

    payload = _safe_json_loads(action.get("payload_json"), {})
    fee_pct = _parse_fee_pct(payload.get("platform_fee_pct"), DEFAULT_PLATFORM_FEE_PCT)
    min_target = _parse_min_profit(payload.get("min_profit_target"), DEFAULT_MIN_PROFIT_TARGET)
    now = utc_now_iso()

    if action["action_type"] == "DISCOUNT":
        menu_id = int(payload.get("menu_id") or action["target_menu_id"])
        orig_disc = float(payload.get("discount_pct", 0.0))

        raw_custom = body.get("custom_discount_pct")
        if raw_custom is not None and str(raw_custom).strip() != "":
            try:
                final_disc = float(raw_custom)
            except (TypeError, ValueError):
                return jsonify({"ok": False, "error": "Diskon kustom harus berupa angka."}), 400
            if not (0.0 <= final_disc <= 100.0):
                return (
                    jsonify({"ok": False, "error": "Diskon kustom harus di antara 0% dan 100%."}),
                    400,
                )
        else:
            final_disc = orig_disc

        sim = simulate_promo_margin(
            menu_id=menu_id,
            discount_pct=final_disc,
            platform_fee_pct=fee_pct,
            min_profit_target=min_target,
        )
        if not sim.get("ok"):
            return jsonify({"ok": False, "error": sim.get("error", "Simulasi gagal.")}), 400

        if sim["risk_status"] == "BONCOS":
            return (
                jsonify(
                    {
                        "ok": False,
                        "guardrail_blocked": True,
                        "error": (
                            f"Guardrail Anti-Boncos menolak persetujuan diskon {sim['discount_pct']:g}% "
                            f"karena laba bersih menjadi {format_rupiah(sim['net_profit'])} (rugi). "
                            f"Maksimal diskon aman untuk target laba {format_rupiah(min_target)} adalah "
                            f"{sim['max_safe_discount_pct']:g}%."
                        ),
                    }
                ),
                400,
            )

        edited = abs(sim["discount_pct"] - orig_disc) > 0.01
        decision = "EDITED_AND_APPROVED" if edited else "APPROVED"
        status_promo = f"Promo -{sim['discount_pct']:g}%" if sim["discount_pct"] > 0 else "Normal"

        payload["before"] = sim["before"]
        payload["after"] = sim["after"]
        payload["risk_status"] = sim["risk_status"]
        payload["original_discount_pct"] = orig_disc
        payload["approved_discount_pct"] = sim["discount_pct"]
        payload["edited"] = edited

        summary = (
            f"{actor_name} {'mengedit lalu menyetujui' if edited else 'menyetujui'} "
            f"diskon {sim['discount_pct']:g}% untuk {sim['menu_name']}"
            + (f" (semula usulan AI {orig_disc:g}%)" if edited else "")
            + f". Estimasi laba bersih: {format_rupiah(sim['net_profit'])}/porsi [{sim['risk_status']}]."
        )
        details = {
            "action_type": "DISCOUNT",
            "menu_id": menu_id,
            "menu_name": sim["menu_name"],
            "original_discount_pct": orig_disc,
            "approved_discount_pct": sim["discount_pct"],
            "platform_fee_pct": fee_pct,
            "before_profit": sim["before"]["net_profit"],
            "after_profit": sim["after"]["net_profit"],
            "risk_status": sim["risk_status"],
        }

        with get_connection() as conn:
            conn.execute(
                "UPDATE menus SET active_discount_pct = ?, status_promo = ? WHERE id = ?",
                (sim["discount_pct"], status_promo, menu_id),
            )
            conn.execute(
                "UPDATE pending_actions SET status = 'APPROVED', risk_status = ?, payload_json = ? WHERE id = ?",
                (sim["risk_status"], json.dumps(payload, ensure_ascii=False), action_id),
            )
            conn.execute(
                """
                INSERT INTO audit_logs (action_id, decision, actor_name, summary, details_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    action_id,
                    decision,
                    actor_name,
                    summary,
                    json.dumps(details, ensure_ascii=False),
                    now,
                ),
            )
            conn.commit()

        return jsonify(
            {
                "ok": True,
                "decision": decision,
                "message": summary,
                "updated_state": build_state(platform_fee_pct=fee_pct),
            }
        )

    if action["action_type"] == "BUNDLE":
        menu_ids = payload.get("menu_ids") or []
        if len(menu_ids) != 2:
            return jsonify({"ok": False, "error": "Data menu paket bundling tidak lengkap."}), 400

        bundle_name = str(payload.get("bundle_name") or action["title"]).strip()
        orig_price = int(round(float(payload.get("bundle_price", 0))))
        raw_custom_price = body.get("custom_bundle_price")

        if raw_custom_price is not None and str(raw_custom_price).strip() != "":
            try:
                final_price = int(round(float(raw_custom_price)))
            except (TypeError, ValueError):
                return jsonify({"ok": False, "error": "Harga bundle kustom harus berupa angka."}), 400
            if final_price <= 0:
                return jsonify({"ok": False, "error": "Harga bundle harus lebih dari 0."}), 400
        else:
            final_price = orig_price

        sim = simulate_bundle_margin(
            menu_id_1=int(menu_ids[0]),
            menu_id_2=int(menu_ids[1]),
            bundle_price=final_price,
            platform_fee_pct=fee_pct,
            min_profit_target=min_target,
        )
        if not sim.get("ok"):
            return jsonify({"ok": False, "error": sim.get("error", "Simulasi bundling gagal.")}), 400

        if sim["risk_status"] == "BONCOS":
            return (
                jsonify(
                    {
                        "ok": False,
                        "guardrail_blocked": True,
                        "error": (
                            f"Guardrail Anti-Boncos menolak harga bundle {format_rupiah(final_price)} "
                            f"karena laba bersih menjadi {format_rupiah(sim['net_profit'])} (rugi). "
                            f"Harga minimal aman adalah {format_rupiah(sim['min_safe_bundle_price'])}."
                        ),
                    }
                ),
                400,
            )

        edited = final_price != orig_price
        decision = "EDITED_AND_APPROVED" if edited else "APPROVED"

        payload["before"] = sim["before"]
        payload["after"] = sim["after"]
        payload["risk_status"] = sim["risk_status"]
        payload["original_bundle_price"] = orig_price
        payload["approved_bundle_price"] = final_price
        payload["bundle_discount_pct"] = sim["bundle_discount_pct"]
        payload["edited"] = edited

        summary = (
            f"{actor_name} {'mengedit lalu menyetujui' if edited else 'menyetujui'} "
            f"paket '{bundle_name}' seharga {format_rupiah(final_price)}"
            + (f" (semula usulan AI {format_rupiah(orig_price)})" if edited else "")
            + f". Estimasi laba bersih: {format_rupiah(sim['net_profit'])}/paket [{sim['risk_status']}]."
        )
        details = {
            "action_type": "BUNDLE",
            "bundle_name": bundle_name,
            "menu_ids": sim["menu_ids"],
            "menu_names": sim["menu_names"],
            "original_bundle_price": orig_price,
            "approved_bundle_price": final_price,
            "total_hpp": sim["total_hpp"],
            "platform_fee_pct": fee_pct,
            "net_profit": sim["net_profit"],
            "risk_status": sim["risk_status"],
        }

        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO bundles (
                    bundle_name, menu_ids_json, bundle_price, total_hpp,
                    platform_fee_pct, net_profit, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'AKTIF', ?)
                """,
                (
                    bundle_name,
                    json.dumps(sim["menu_ids"]),
                    final_price,
                    sim["total_hpp"],
                    fee_pct,
                    sim["net_profit"],
                    now,
                ),
            )
            conn.execute(
                "UPDATE pending_actions SET status = 'APPROVED', risk_status = ?, payload_json = ? WHERE id = ?",
                (sim["risk_status"], json.dumps(payload, ensure_ascii=False), action_id),
            )
            conn.execute(
                """
                INSERT INTO audit_logs (action_id, decision, actor_name, summary, details_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    action_id,
                    decision,
                    actor_name,
                    summary,
                    json.dumps(details, ensure_ascii=False),
                    now,
                ),
            )
            conn.commit()

        return jsonify(
            {
                "ok": True,
                "decision": decision,
                "message": summary,
                "updated_state": build_state(platform_fee_pct=fee_pct),
            }
        )

    return jsonify({"ok": False, "error": f"Jenis aksi '{action['action_type']}' tidak dikenali."}), 400


@app.route("/api/actions/<int:action_id>/reject", methods=["POST"])
def api_reject_action(action_id: int):
    """Reject a pending action without modifying menus or bundles, logging the decision."""
    body = request.get_json(silent=True) or {}
    actor_name = str(body.get("actor_name") or "Pemilik UMKM").strip() or "Pemilik UMKM"
    reason = str(body.get("reason") or "Ditolak oleh pemilik usaha").strip() or "Ditolak oleh pemilik usaha"

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM pending_actions WHERE id = ?", (action_id,)).fetchone()
        if not row:
            return jsonify({"ok": False, "error": f"Aksi #{action_id} tidak ditemukan."}), 404

        action = dict(row)
        if action["status"] != "PENDING":
            return (
                jsonify(
                    {
                        "ok": False,
                        "error": f"Aksi #{action_id} sudah berstatus {action['status']}.",
                    }
                ),
                409,
            )

        summary = f"{actor_name} menolak usulan '{action['title']}'. Alasan: {reason}"
        details = {
            "action_type": action["action_type"],
            "title": action["title"],
            "reason": reason,
            "risk_status": action["risk_status"],
        }

        conn.execute("UPDATE pending_actions SET status = 'REJECTED' WHERE id = ?", (action_id,))
        conn.execute(
            """
            INSERT INTO audit_logs (action_id, decision, actor_name, summary, details_json, created_at)
            VALUES (?, 'REJECTED', ?, ?, ?, ?)
            """,
            (
                action_id,
                actor_name,
                summary,
                json.dumps(details, ensure_ascii=False),
                utc_now_iso(),
            ),
        )
        conn.commit()

    return jsonify(
        {
            "ok": True,
            "message": summary,
            "updated_state": build_state(),
        }
    )


@app.route("/api/demo/reset", methods=["POST"])
def api_demo_reset():
    """Reset the SQLite database back to clean synthetic demo data."""
    seed_database(force_reset=True)
    return jsonify(
        {
            "ok": True,
            "message": "Data demo Dapur Geprek & Kopi Nusantara berhasil direset ke kondisi awal.",
            "updated_state": build_state(),
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
