"""Deterministic financial tools and Anti-Boncos guardrails for PromoGuard."""

from __future__ import annotations

import json
import math
from typing import Any

from database import get_connection, utc_now_iso


def format_rupiah(value: int | float) -> str:
    """Format a numeric value as Indonesian Rupiah string."""
    amount = int(round(value))
    sign = "-" if amount < 0 else ""
    return f"{sign}Rp{abs(amount):,}".replace(",", ".")


def _classify_performance(weekly_sales: int) -> str:
    if weekly_sales >= 60:
        return "LARIS"
    if weekly_sales >= 20:
        return "SEDANG"
    return "SEPI"


def _classify_risk(net_profit: int, min_profit_target: int) -> str:
    if net_profit <= 0:
        return "BONCOS"
    if net_profit < min_profit_target:
        return "WASPADA"
    return "AMAN"


def _calc_discount_numbers(
    base_price: int, hpp: int, discount_pct: float, platform_fee_pct: float
) -> dict[str, int]:
    effective_price = round(base_price * (1 - discount_pct / 100.0))
    platform_fee = round(effective_price * (platform_fee_pct / 100.0))
    net_revenue = effective_price - platform_fee
    net_profit = net_revenue - hpp
    return {
        "effective_price": effective_price,
        "platform_fee": platform_fee,
        "net_revenue": net_revenue,
        "net_profit": net_profit,
    }


def _calc_max_safe_discount_pct(
    base_price: int, hpp: int, platform_fee_pct: float, min_profit_target: int
) -> float:
    keep_ratio = 1.0 - (platform_fee_pct / 100.0)
    if base_price <= 0 or keep_ratio <= 0:
        return 0.0

    min_effective_price = (hpp + min_profit_target) / keep_ratio
    if min_effective_price >= base_price:
        return 0.0

    raw_max = (1.0 - (min_effective_price / base_price)) * 100.0
    candidate = max(0.0, math.floor(raw_max * 10) / 10.0)

    # Guard against integer rounding boundary so candidate strictly meets target
    while candidate > 0:
        nums = _calc_discount_numbers(base_price, hpp, candidate, platform_fee_pct)
        if nums["net_profit"] >= min_profit_target:
            break
        candidate = round(candidate - 0.1, 1)

    return max(0.0, candidate)


def _calc_min_safe_bundle_price(
    total_hpp: int, platform_fee_pct: float, min_profit_target: int
) -> int:
    keep_ratio = 1.0 - (platform_fee_pct / 100.0)
    if keep_ratio <= 0:
        return total_hpp + min_profit_target

    candidate = math.ceil((total_hpp + min_profit_target) / keep_ratio)
    while True:
        fee = round(candidate * (platform_fee_pct / 100.0))
        if candidate - fee - total_hpp >= min_profit_target:
            break
        candidate += 1
    return candidate


def _fetch_menu_by_id(menu_id: int) -> dict[str, Any] | None:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM menus WHERE id = ?", (int(menu_id),)).fetchone()
    return dict(row) if row else None


def get_menu_performance(
    platform_fee_pct: float = 25.0,
    min_profit_target: int = 5000,
) -> dict[str, Any]:
    """Read all menus from SQLite and calculate exact current net profit, tier, and safe max discount.

    Args:
        platform_fee_pct: Persentase komisi platform/aplikasi online (default 25.0).
        min_profit_target: Target laba bersih minimal per porsi dalam Rupiah (default 5000).
    """
    try:
        fee_pct = float(platform_fee_pct)
        min_target = int(round(float(min_profit_target)))
    except (TypeError, ValueError):
        return {"ok": False, "error": "platform_fee_pct dan min_profit_target harus berupa angka."}

    if not (0.0 <= fee_pct < 100.0):
        return {"ok": False, "error": "platform_fee_pct harus berada di antara 0 dan < 100."}
    if min_target < 0:
        return {"ok": False, "error": "min_profit_target tidak boleh negatif."}

    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM menus ORDER BY id ASC").fetchall()

    menus: list[dict[str, Any]] = []
    profits: list[int] = []
    counts = {"LARIS": 0, "SEDANG": 0, "SEPI": 0}

    for row in rows:
        item = dict(row)
        base_price = int(item["base_price"])
        hpp = int(item["hpp"])
        nums = _calc_discount_numbers(
            base_price=base_price,
            hpp=hpp,
            discount_pct=float(item["active_discount_pct"]),
            platform_fee_pct=fee_pct,
        )
        effective_price = nums["effective_price"]
        margin_pct = round((nums["net_profit"] / effective_price) * 100.0, 1) if effective_price > 0 else 0.0
        perf_cat = _classify_performance(int(item["weekly_sales"]))
        max_safe_disc = _calc_max_safe_discount_pct(base_price, hpp, fee_pct, min_target)
        counts[perf_cat] += 1
        profits.append(nums["net_profit"])

        menus.append(
            {
                "id": int(item["id"]),
                "name": item["name"],
                "category": item["category"],
                "hpp": hpp,
                "base_price": base_price,
                "active_discount_pct": float(item["active_discount_pct"]),
                "weekly_sales": int(item["weekly_sales"]),
                "status_promo": item["status_promo"],
                "effective_price": effective_price,
                "platform_fee": nums["platform_fee"],
                "net_revenue": nums["net_revenue"],
                "net_profit": nums["net_profit"],
                "margin_pct": margin_pct,
                "max_safe_discount_pct": max_safe_disc,
                "performance_category": perf_cat,
            }
        )

    sorted_by_sales = sorted(menus, key=lambda m: m["weekly_sales"])
    avg_profit = round(sum(profits) / len(profits)) if profits else 0

    return {
        "ok": True,
        "platform_fee_pct": fee_pct,
        "min_profit_target": min_target,
        "summary": {
            "total_menus": len(menus),
            "laris_count": counts["LARIS"],
            "sedang_count": counts["SEDANG"],
            "sepi_count": counts["SEPI"],
            "avg_net_profit": avg_profit,
            "top_selling_menu": sorted_by_sales[-1]["name"] if sorted_by_sales else None,
            "slowest_menus": [m["name"] for m in sorted_by_sales if m["performance_category"] == "SEPI"],
        },
        "menus": menus,
    }


def simulate_promo_margin(
    menu_id: int,
    discount_pct: float,
    platform_fee_pct: float = 25.0,
    min_profit_target: int = 5000,
) -> dict[str, Any]:
    """Deterministically simulate exact menu margin after discount and platform commission.

    Args:
        menu_id: ID menu pada tabel menus.
        discount_pct: Besaran diskon dalam persen (0 - 100).
        platform_fee_pct: Persentase komisi aplikasi online (default 25.0).
        min_profit_target: Target laba bersih minimal per porsi dalam Rupiah (default 5000).
    """
    try:
        m_id = int(menu_id)
        disc = float(discount_pct)
        fee_pct = float(platform_fee_pct)
        min_target = int(round(float(min_profit_target)))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Parameter simulasi tidak valid (harus berupa angka)."}

    if not (0.0 <= disc <= 100.0):
        return {"ok": False, "error": "discount_pct harus berada di antara 0 dan 100."}
    if not (0.0 <= fee_pct < 100.0):
        return {"ok": False, "error": "platform_fee_pct harus berada di antara 0 dan < 100."}
    if min_target < 0:
        return {"ok": False, "error": "min_profit_target tidak boleh negatif."}

    menu = _fetch_menu_by_id(m_id)
    if not menu:
        return {"ok": False, "error": f"Menu dengan id={m_id} tidak ditemukan di database."}

    base_price = int(menu["base_price"])
    hpp = int(menu["hpp"])
    active_disc = float(menu["active_discount_pct"])

    before = _calc_discount_numbers(base_price, hpp, active_disc, fee_pct)
    after = _calc_discount_numbers(base_price, hpp, disc, fee_pct)

    max_safe_disc = _calc_max_safe_discount_pct(base_price, hpp, fee_pct, min_target)
    break_even_disc = _calc_max_safe_discount_pct(base_price, hpp, fee_pct, 1)
    risk_status = _classify_risk(after["net_profit"], min_target)
    margin_pct = (
        round((after["net_profit"] / after["effective_price"]) * 100.0, 1)
        if after["effective_price"] > 0
        else 0.0
    )

    return {
        "ok": True,
        "menu_id": m_id,
        "menu_name": menu["name"],
        "category": menu["category"],
        "weekly_sales": int(menu["weekly_sales"]),
        "hpp": hpp,
        "base_price": base_price,
        "current_active_discount_pct": active_disc,
        "discount_pct": round(disc, 2),
        "platform_fee_pct": fee_pct,
        "min_profit_target": min_target,
        "discounted_price": after["effective_price"],
        "platform_fee": after["platform_fee"],
        "net_revenue": after["net_revenue"],
        "net_profit": after["net_profit"],
        "margin_pct": margin_pct,
        "profit_delta": after["net_profit"] - before["net_profit"],
        "max_safe_discount_pct": max_safe_disc,
        "break_even_discount_pct": break_even_disc,
        "risk_status": risk_status,
        "before": {
            "discount_pct": active_disc,
            "price": before["effective_price"],
            "platform_fee": before["platform_fee"],
            "net_revenue": before["net_revenue"],
            "net_profit": before["net_profit"],
        },
        "after": {
            "discount_pct": round(disc, 2),
            "price": after["effective_price"],
            "platform_fee": after["platform_fee"],
            "net_revenue": after["net_revenue"],
            "net_profit": after["net_profit"],
        },
    }


def simulate_bundle_margin(
    menu_id_1: int,
    menu_id_2: int,
    bundle_price: int,
    platform_fee_pct: float = 25.0,
    min_profit_target: int = 5000,
) -> dict[str, Any]:
    """Deterministically simulate exact margin for a 2-menu bundle before proposing it.

    Args:
        menu_id_1: ID menu pertama (misal menu paling laris).
        menu_id_2: ID menu kedua (misal menu sepi).
        bundle_price: Harga jual paket bundling dalam Rupiah.
        platform_fee_pct: Persentase komisi aplikasi online (default 25.0).
        min_profit_target: Target laba bersih minimal per paket dalam Rupiah (default 5000).
    """
    try:
        id1 = int(menu_id_1)
        id2 = int(menu_id_2)
        b_price = int(round(float(bundle_price)))
        fee_pct = float(platform_fee_pct)
        min_target = int(round(float(min_profit_target)))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Parameter simulasi bundling tidak valid."}

    if id1 == id2:
        return {"ok": False, "error": "Paket bundling harus menggabungkan 2 menu yang berbeda."}
    if b_price <= 0:
        return {"ok": False, "error": "bundle_price harus lebih dari 0."}
    if not (0.0 <= fee_pct < 100.0):
        return {"ok": False, "error": "platform_fee_pct harus berada di antara 0 dan < 100."}
    if min_target < 0:
        return {"ok": False, "error": "min_profit_target tidak boleh negatif."}

    m1 = _fetch_menu_by_id(id1)
    m2 = _fetch_menu_by_id(id2)
    if not m1 or not m2:
        missing = id1 if not m1 else id2
        return {"ok": False, "error": f"Menu dengan id={missing} tidak ditemukan di database."}

    total_hpp = int(m1["hpp"]) + int(m2["hpp"])
    normal_total_price = int(m1["base_price"]) + int(m2["base_price"])
    normal_fee = round(normal_total_price * (fee_pct / 100.0))
    normal_net_revenue = normal_total_price - normal_fee
    normal_net_profit = normal_net_revenue - total_hpp

    platform_fee = round(b_price * (fee_pct / 100.0))
    net_revenue = b_price - platform_fee
    net_profit = net_revenue - total_hpp

    min_safe_price = _calc_min_safe_bundle_price(total_hpp, fee_pct, min_target)
    recommended_price = int(math.ceil(min_safe_price / 500.0) * 500)
    bundle_discount_pct = (
        round((1.0 - (b_price / normal_total_price)) * 100.0, 1) if normal_total_price > 0 else 0.0
    )
    risk_status = _classify_risk(net_profit, min_target)

    return {
        "ok": True,
        "menu_ids": [id1, id2],
        "menu_names": [m1["name"], m2["name"]],
        "menus": [
            {
                "id": id1,
                "name": m1["name"],
                "base_price": int(m1["base_price"]),
                "hpp": int(m1["hpp"]),
                "weekly_sales": int(m1["weekly_sales"]),
            },
            {
                "id": id2,
                "name": m2["name"],
                "base_price": int(m2["base_price"]),
                "hpp": int(m2["hpp"]),
                "weekly_sales": int(m2["weekly_sales"]),
            },
        ],
        "total_hpp": total_hpp,
        "normal_total_price": normal_total_price,
        "bundle_price": b_price,
        "bundle_discount_pct": bundle_discount_pct,
        "platform_fee_pct": fee_pct,
        "min_profit_target": min_target,
        "platform_fee": platform_fee,
        "net_revenue": net_revenue,
        "net_profit": net_profit,
        "profit_delta": net_profit - normal_net_profit,
        "min_safe_bundle_price": min_safe_price,
        "recommended_bundle_price": recommended_price,
        "risk_status": risk_status,
        "before": {
            "price": normal_total_price,
            "platform_fee": normal_fee,
            "net_revenue": normal_net_revenue,
            "net_profit": normal_net_profit,
        },
        "after": {
            "price": b_price,
            "platform_fee": platform_fee,
            "net_revenue": net_revenue,
            "net_profit": net_profit,
        },
    }


def propose_discount_promo(
    menu_id: int,
    discount_pct: float,
    platform_fee_pct: float = 25.0,
    min_profit_target: int = 5000,
    reasoning: str = "",
) -> dict[str, Any]:
    """Queue a discount promo draft into pending_actions (HITL). NEVER modifies menus table.

    Hard Anti-Boncos guardrail: refuses proposals where net_profit <= 0.
    """
    sim = simulate_promo_margin(
        menu_id=menu_id,
        discount_pct=discount_pct,
        platform_fee_pct=platform_fee_pct,
        min_profit_target=min_profit_target,
    )
    if not sim.get("ok"):
        return {
            "ok": False,
            "guardrail_blocked": False,
            "error": sim.get("error", "Simulasi gagal."),
        }

    if sim["risk_status"] == "BONCOS":
        return {
            "ok": False,
            "guardrail_blocked": True,
            "risk_status": "BONCOS",
            "menu_id": sim["menu_id"],
            "menu_name": sim["menu_name"],
            "discount_pct": sim["discount_pct"],
            "net_profit": sim["net_profit"],
            "max_safe_discount_pct": sim["max_safe_discount_pct"],
            "message": (
                f"GUARDRAIL ANTI-BONCOS MENOLAK usulan diskon {sim['discount_pct']:g}% untuk "
                f"{sim['menu_name']}: setelah komisi {sim['platform_fee_pct']:g}% "
                f"({format_rupiah(sim['platform_fee'])}) dan HPP ({format_rupiah(sim['hpp'])}), "
                f"laba bersih menjadi {format_rupiah(sim['net_profit'])} (RUGI/BONCOS). "
                f"Diskon maksimal yang aman untuk target laba minimal "
                f"{format_rupiah(sim['min_profit_target'])} adalah {sim['max_safe_discount_pct']:g}%."
            ),
            "simulation": sim,
        }

    clean_reasoning = (reasoning or "").strip() or (
        f"Usulan diskon {sim['discount_pct']:g}% untuk mendorong penjualan {sim['menu_name']} "
        f"dengan estimasi laba bersih {format_rupiah(sim['net_profit'])}/porsi."
    )
    title = f"Diskon {sim['discount_pct']:g}% — {sim['menu_name']}"
    payload = {
        "menu_id": sim["menu_id"],
        "menu_name": sim["menu_name"],
        "category": sim["category"],
        "weekly_sales": sim["weekly_sales"],
        "hpp": sim["hpp"],
        "base_price": sim["base_price"],
        "current_active_discount_pct": sim["current_active_discount_pct"],
        "discount_pct": sim["discount_pct"],
        "platform_fee_pct": sim["platform_fee_pct"],
        "min_profit_target": sim["min_profit_target"],
        "max_safe_discount_pct": sim["max_safe_discount_pct"],
        "before": sim["before"],
        "after": sim["after"],
        "risk_status": sim["risk_status"],
    }

    now = utc_now_iso()
    updated_existing = False
    with get_connection() as conn:
        existing = conn.execute(
            """
            SELECT id FROM pending_actions
            WHERE action_type = 'DISCOUNT' AND target_menu_id = ? AND status = 'PENDING'
            ORDER BY id DESC LIMIT 1
            """,
            (sim["menu_id"],),
        ).fetchone()

        if existing:
            action_id = int(existing["id"])
            updated_existing = True
            conn.execute(
                """
                UPDATE pending_actions
                SET title = ?, payload_json = ?, ai_reasoning = ?, risk_status = ?, created_at = ?
                WHERE id = ?
                """,
                (
                    title,
                    json.dumps(payload, ensure_ascii=False),
                    clean_reasoning,
                    sim["risk_status"],
                    now,
                    action_id,
                ),
            )
        else:
            cur = conn.execute(
                """
                INSERT INTO pending_actions (
                    action_type, target_menu_id, title, payload_json,
                    ai_reasoning, risk_status, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (
                    "DISCOUNT",
                    sim["menu_id"],
                    title,
                    json.dumps(payload, ensure_ascii=False),
                    clean_reasoning,
                    sim["risk_status"],
                    now,
                ),
            )
            action_id = int(cur.lastrowid)
        conn.commit()

    action_verb = "diperbarui pada" if updated_existing else "berhasil masuk ke"
    return {
        "ok": True,
        "guardrail_blocked": False,
        "updated_existing": updated_existing,
        "action_id": action_id,
        "status": "PENDING",
        "risk_status": sim["risk_status"],
        "message": (
            f"Draf promo #{action_id} ('{title}') {action_verb} Antrean Persetujuan Pemilik "
            f"dengan status {sim['risk_status']} dan estimasi laba {format_rupiah(sim['net_profit'])}/porsi. "
            f"Katalog menu BELUM berubah."
        ),
        "simulation": sim,
    }


def propose_bundle_promo(
    menu_id_1: int,
    menu_id_2: int,
    bundle_name: str,
    bundle_price: int,
    platform_fee_pct: float = 25.0,
    min_profit_target: int = 5000,
    reasoning: str = "",
) -> dict[str, Any]:
    """Queue a 2-menu bundle draft into pending_actions (HITL). NEVER modifies bundles table.

    Hard Anti-Boncos guardrail: refuses proposals where net_profit <= 0.
    """
    sim = simulate_bundle_margin(
        menu_id_1=menu_id_1,
        menu_id_2=menu_id_2,
        bundle_price=bundle_price,
        platform_fee_pct=platform_fee_pct,
        min_profit_target=min_profit_target,
    )
    if not sim.get("ok"):
        return {
            "ok": False,
            "guardrail_blocked": False,
            "error": sim.get("error", "Simulasi bundling gagal."),
        }

    clean_name = (bundle_name or "").strip() or f"Paket Hemat {sim['menu_names'][0]} + {sim['menu_names'][1]}"

    if sim["risk_status"] == "BONCOS":
        return {
            "ok": False,
            "guardrail_blocked": True,
            "risk_status": "BONCOS",
            "bundle_name": clean_name,
            "bundle_price": sim["bundle_price"],
            "net_profit": sim["net_profit"],
            "min_safe_bundle_price": sim["min_safe_bundle_price"],
            "recommended_bundle_price": sim["recommended_bundle_price"],
            "message": (
                f"GUARDRAIL ANTI-BONCOS MENOLAK paket '{clean_name}' seharga "
                f"{format_rupiah(sim['bundle_price'])}: setelah komisi {sim['platform_fee_pct']:g}% "
                f"({format_rupiah(sim['platform_fee'])}) dan total HPP ({format_rupiah(sim['total_hpp'])}), "
                f"laba bersih menjadi {format_rupiah(sim['net_profit'])} (RUGI/BONCOS). "
                f"Harga bundle minimal agar untung minimal {format_rupiah(sim['min_profit_target'])} "
                f"adalah {format_rupiah(sim['min_safe_bundle_price'])} "
                f"(saran harga rapi: {format_rupiah(sim['recommended_bundle_price'])})."
            ),
            "simulation": sim,
        }

    clean_reasoning = (reasoning or "").strip() or (
        f"Bundling menggabungkan {sim['menu_names'][0]} dan {sim['menu_names'][1]} "
        f"dengan estimasi laba bersih {format_rupiah(sim['net_profit'])}/paket."
    )
    title = f"Bundle: {clean_name}"
    payload = {
        "bundle_name": clean_name,
        "menu_ids": sim["menu_ids"],
        "menu_names": sim["menu_names"],
        "menus": sim["menus"],
        "total_hpp": sim["total_hpp"],
        "normal_total_price": sim["normal_total_price"],
        "bundle_price": sim["bundle_price"],
        "bundle_discount_pct": sim["bundle_discount_pct"],
        "platform_fee_pct": sim["platform_fee_pct"],
        "min_profit_target": sim["min_profit_target"],
        "min_safe_bundle_price": sim["min_safe_bundle_price"],
        "recommended_bundle_price": sim["recommended_bundle_price"],
        "before": sim["before"],
        "after": sim["after"],
        "risk_status": sim["risk_status"],
    }

    target_pair = sorted(int(mid) for mid in sim["menu_ids"])
    now = utc_now_iso()
    updated_existing = False
    existing_id: int | None = None

    with get_connection() as conn:
        pending_bundles = conn.execute(
            "SELECT id, payload_json FROM pending_actions WHERE action_type = 'BUNDLE' AND status = 'PENDING' ORDER BY id DESC"
        ).fetchall()
        for row in pending_bundles:
            try:
                existing_payload = json.loads(row["payload_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                continue
            existing_ids = existing_payload.get("menu_ids") or []
            if len(existing_ids) == 2 and sorted(int(mid) for mid in existing_ids) == target_pair:
                existing_id = int(row["id"])
                break

        if existing_id is not None:
            action_id = existing_id
            updated_existing = True
            conn.execute(
                """
                UPDATE pending_actions
                SET title = ?, payload_json = ?, ai_reasoning = ?, risk_status = ?, created_at = ?
                WHERE id = ?
                """,
                (
                    title,
                    json.dumps(payload, ensure_ascii=False),
                    clean_reasoning,
                    sim["risk_status"],
                    now,
                    action_id,
                ),
            )
        else:
            cur = conn.execute(
                """
                INSERT INTO pending_actions (
                    action_type, target_menu_id, title, payload_json,
                    ai_reasoning, risk_status, status, created_at
                )
                VALUES (?, NULL, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (
                    "BUNDLE",
                    title,
                    json.dumps(payload, ensure_ascii=False),
                    clean_reasoning,
                    sim["risk_status"],
                    now,
                ),
            )
            action_id = int(cur.lastrowid)
        conn.commit()

    action_verb = "diperbarui pada" if updated_existing else "berhasil masuk ke"
    return {
        "ok": True,
        "guardrail_blocked": False,
        "updated_existing": updated_existing,
        "action_id": action_id,
        "status": "PENDING",
        "risk_status": sim["risk_status"],
        "message": (
            f"Draf bundling #{action_id} ('{clean_name}') {action_verb} Antrean Persetujuan Pemilik "
            f"dengan status {sim['risk_status']} dan estimasi laba {format_rupiah(sim['net_profit'])}/paket. "
            f"Tabel bundle aktif BELUM berubah."
        ),
        "simulation": sim,
    }
