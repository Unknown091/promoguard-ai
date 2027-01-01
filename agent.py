"""Gemini 2.5 Flash agent orchestration with manual tool-calling trace and HITL enforcement."""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Callable

from google import genai
from google.genai import types

from tools import (
    format_rupiah,
    get_menu_performance,
    propose_bundle_promo,
    propose_discount_promo,
    simulate_bundle_margin,
    simulate_promo_margin,
)

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash-lite"
MAX_ITERATIONS = 12
RATE_LIMIT_RETRY_DELAY_SECONDS = 4
RATE_LIMIT_MAX_RETRIES = 1
PLACEHOLDER_KEYS = {
    "",
    "your_gemini_api_key_here",
    "your-api-key-here",
    "isi_api_key_anda",
    "changeme",
}

TOOL_REGISTRY: dict[str, Callable[..., dict[str, Any]]] = {
    "get_menu_performance": get_menu_performance,
    "simulate_promo_margin": simulate_promo_margin,
    "simulate_bundle_margin": simulate_bundle_margin,
    "propose_discount_promo": propose_discount_promo,
    "propose_bundle_promo": propose_bundle_promo,
}

TOOL_DECLARATIONS = [
    types.FunctionDeclaration(
        name="get_menu_performance",
        description=(
            "Membaca seluruh katalog menu dari database SQLite beserta penjualan 7 hari terakhir, "
            "HPP, harga jual, diskon aktif, potongan komisi aplikasi, laba bersih saat ini, "
            "kategori performa (LARIS / SEDANG / SEPI), serta batas diskon maksimal aman "
            "(max_safe_discount_pct) untuk setiap menu agar langsung memenuhi target laba minimal."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "platform_fee_pct": types.Schema(
                    type=types.Type.NUMBER,
                    description="Persentase komisi aplikasi online (default 25.0).",
                ),
                "min_profit_target": types.Schema(
                    type=types.Type.INTEGER,
                    description="Target laba bersih minimal per porsi dalam Rupiah (default 5000).",
                ),
            },
        ),
    ),
    types.FunctionDeclaration(
        name="simulate_promo_margin",
        description=(
            "Menghitung simulasi deterministik margin bersih menu tertentu setelah diskon "
            "dan komisi aplikasi online. Mengembalikan status risiko (AMAN / WASPADA / BONCOS) "
            "serta diskon maksimal aman (max_safe_discount_pct)."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "menu_id": types.Schema(
                    type=types.Type.INTEGER,
                    description="ID menu pada database.",
                ),
                "discount_pct": types.Schema(
                    type=types.Type.NUMBER,
                    description="Persentase diskon yang ingin disimulasikan (0 - 100).",
                ),
                "platform_fee_pct": types.Schema(
                    type=types.Type.NUMBER,
                    description="Persentase komisi aplikasi online.",
                ),
                "min_profit_target": types.Schema(
                    type=types.Type.INTEGER,
                    description="Target laba bersih minimal per porsi dalam Rupiah.",
                ),
            },
            required=["menu_id", "discount_pct"],
        ),
    ),
    types.FunctionDeclaration(
        name="simulate_bundle_margin",
        description=(
            "Menghitung simulasi deterministik margin bersih paket bundling 2 menu sebelum diajukan "
            "ke antrean persetujuan. Mengembalikan total harga normal, persen diskon efektif, total HPP, "
            "komisi aplikasi, laba bersih, status risiko (AMAN / WASPADA / BONCOS), serta "
            "harga minimal aman (min_safe_bundle_price)."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "menu_id_1": types.Schema(
                    type=types.Type.INTEGER,
                    description="ID menu pertama (misal menu laris).",
                ),
                "menu_id_2": types.Schema(
                    type=types.Type.INTEGER,
                    description="ID menu kedua (misal menu sepi).",
                ),
                "bundle_price": types.Schema(
                    type=types.Type.INTEGER,
                    description="Harga jual paket bundling yang disimulasikan dalam Rupiah.",
                ),
                "platform_fee_pct": types.Schema(
                    type=types.Type.NUMBER,
                    description="Persentase komisi aplikasi online (default 25.0).",
                ),
                "min_profit_target": types.Schema(
                    type=types.Type.INTEGER,
                    description="Target laba bersih minimal per paket dalam Rupiah (default 5000).",
                ),
            },
            required=["menu_id_1", "menu_id_2", "bundle_price"],
        ),
    ),
    types.FunctionDeclaration(
        name="propose_discount_promo",
        description=(
            "Mengajukan draf promo diskon ke tabel pending_actions (Antrean Persetujuan Human-in-the-Loop). "
            "TIDAK mengubah katalog menu secara langsung. Dilengkapi guardrail keras Anti-Boncos: "
            "jika net_profit <= 0 maka backend otomatis menolak draf."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "menu_id": types.Schema(
                    type=types.Type.INTEGER,
                    description="ID menu target promo.",
                ),
                "discount_pct": types.Schema(
                    type=types.Type.NUMBER,
                    description="Persentase diskon yang diusulkan.",
                ),
                "platform_fee_pct": types.Schema(
                    type=types.Type.NUMBER,
                    description="Persentase komisi aplikasi online.",
                ),
                "min_profit_target": types.Schema(
                    type=types.Type.INTEGER,
                    description="Target laba bersih minimal per porsi (Rupiah).",
                ),
                "reasoning": types.Schema(
                    type=types.Type.STRING,
                    description="Alasan bisnis singkat mengapa diskon ini diusulkan.",
                ),
            },
            required=["menu_id", "discount_pct", "platform_fee_pct", "min_profit_target", "reasoning"],
        ),
    ),
    types.FunctionDeclaration(
        name="propose_bundle_promo",
        description=(
            "Mengajukan draf paket bundling 2 menu ke tabel pending_actions (Antrean Persetujuan Human-in-the-Loop). "
            "TIDAK mengubah tabel bundles secara langsung. Dilengkapi guardrail keras Anti-Boncos: "
            "jika net_profit <= 0 maka backend otomatis menolak draf."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "menu_id_1": types.Schema(
                    type=types.Type.INTEGER,
                    description="ID menu pertama (misal menu laris).",
                ),
                "menu_id_2": types.Schema(
                    type=types.Type.INTEGER,
                    description="ID menu kedua (misal menu sepi).",
                ),
                "bundle_name": types.Schema(
                    type=types.Type.STRING,
                    description="Nama paket bundling yang menarik bagi pelanggan UMKM.",
                ),
                "bundle_price": types.Schema(
                    type=types.Type.INTEGER,
                    description="Harga jual paket bundling dalam Rupiah.",
                ),
                "platform_fee_pct": types.Schema(
                    type=types.Type.NUMBER,
                    description="Persentase komisi aplikasi online.",
                ),
                "min_profit_target": types.Schema(
                    type=types.Type.INTEGER,
                    description="Target laba bersih minimal per paket (Rupiah).",
                ),
                "reasoning": types.Schema(
                    type=types.Type.STRING,
                    description="Alasan strategis mengapa pasangan menu dan harga ini diusulkan.",
                ),
            },
            required=[
                "menu_id_1",
                "menu_id_2",
                "bundle_name",
                "bundle_price",
                "platform_fee_pct",
                "min_profit_target",
                "reasoning",
            ],
        ),
    ),
]


def is_gemini_configured() -> bool:
    """Return True if a non-placeholder GEMINI_API_KEY is available."""
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    return bool(key) and key.lower() not in PLACEHOLDER_KEYS


def get_model_name() -> str:
    """Return configured Gemini model name."""
    return (os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _build_system_instruction(platform_fee_pct: float, min_profit_target: int) -> str:
    return f"""Anda adalah **PromoGuard**, Agen AI Strategi Promo & Harga "Anti-Boncos" untuk UMKM kuliner online **"Dapur Geprek & Kopi Nusantara"**.

Misi utama Anda adalah melindungi pemilik UMKM dari kerugian (boncos) akibat potongan komisi aplikasi pesan-antar online dan diskon berlebihan.

Parameter aktif dari panel kontrol pengguna:
- Potongan komisi aplikasi default: {platform_fee_pct:g}%
- Target laba bersih minimal default: {format_rupiah(min_profit_target)}

PRINSIP & URUTAN KERJA WAJIB (Cepat, Efisien & Hemat Kuota API):
1. **Ambil Data Nyata Terlebih Dahulu**: Selalu panggil `get_menu_performance(platform_fee_pct={platform_fee_pct:g}, min_profit_target={min_profit_target})` di langkah pertama untuk memeriksa katalog aktual, HPP, harga jual, diskon aktif, penjualan 7 hari terakhir, dan **`max_safe_discount_pct`** setiap menu. Jangan pernah menebak nama menu, ID, HPP, atau angka penjualan.
2. **Gunakan `max_safe_discount_pct` Secara Langsung & Efisien**:
   - Setelah menerima hasil `get_menu_performance`, **langsung gunakan nilai `max_safe_discount_pct`** untuk memilih angka diskon aman (bulatkan rapi ke bawah, misalnya 5%, 7%, atau 10% selama masih <= `max_safe_discount_pct`). Jangan membuang langkah dengan menebak-nebak banyak angka diskon berulang kali!
   - Cukup panggil `simulate_promo_margin` satu kali per kandidat terpilih dengan angka diskon final tersebut untuk verifikasi deterministik sebelum mengajukan draf.
3. **Panggil Tool Secara Paralel Bila Memproses Lebih Dari 1 Menu**:
   - Jika Anda memproses 2 menu sekaligus (misalnya 2 menu paling sepi atau 2 menu yang diminta pengguna), **gabungkan pemanggilan `simulate_promo_margin` untuk kedua menu dalam satu giliran paralel**, lalu gabungkan pemanggilan `propose_discount_promo` untuk kedua menu dalam satu giliran paralel berikutnya agar sangat cepat dan hemat kuota API.
4. **Verifikasi Proteksi Anti-Boncos**:
   - Jika pengguna meminta besaran diskon tertentu (misalnya 50%) yang ternyata membuat `net_profit <= 0` (`BONCOS`), panggil `propose_discount_promo` dengan angka permintaan pengguna satu kali agar sistem backend memverifikasi dan mencatat pemblokiran resmi.
   - Setelah ditolak, jelaskan perhitungan kerugiannya secara transparan (harga setelah diskon, potongan komisi, HPP, laba minus) dan segera usulkan alternatif aman memakai `max_safe_discount_pct` (bulatkan rapi ke bawah) atau paket bundling yang menguntungkan.
5. **Pengajuan Bundling Cerdas**:
   - Saat diminta membuat paket bundling, pilih pasangan menu yang logis berdasarkan data `get_menu_performance` (misal menu paling laris + menu paling sepi).
   - WAJIB selalu memanggil `simulate_bundle_margin` terlebih dahulu untuk memverifikasi harga bundle, persen diskon efektif, potongan komisi, dan memastikan laba bersih memenuhi target minimal — JANGAN melakukan trial-and-error dengan memanggil `propose_bundle_promo` berkali-kali agar tidak terjadi pengajuan draf bundle ganda.
   - Setelah simulasi dinyatakan aman dan menarik dibanding harga satuan, panggil `propose_bundle_promo` satu kali dengan harga final yang sudah terverifikasi.
6. **Kepatuhan Ketat Persetujuan Pemilik**:
   - Anda TIDAK BOLEH mengubah harga/diskon menu secara langsung.
   - Setiap draf promo/bundling hanya masuk ke **Antrean Persetujuan Pemilik**.
   - Pada jawaban akhir Anda, WAJIB tegaskan kepada pemilik UMKM bahwa **seluruh usulan masih berstatus menunggu konfirmasi di panel Antrean Persetujuan Pemilik dan BELUM mengubah harga katalog aktif** sampai pemilik meninjau dan menekan tombol Setujui.
7. **Gaya Komunikasi**:
   - Gunakan Bahasa Indonesia yang jelas, ramah, rapi, dan mudah dipahami pemilik UMKM (hindari istilah teknis internal).
   - Patuhi batasan dari instruksi pengguna (contoh: jika diminta "maksimal 2 menu", ajukan paling banyak 2 draf promo).
   - Sajikan poin ringkas dengan nominal Rupiah (misal Rp29.300)."""


def _summarize_tool_result(tool_name: str, args: dict[str, Any], result: dict[str, Any]) -> str:
    """Create a concise, human-readable Indonesian summary for the Agent Trace UI."""
    if not result.get("ok"):
        if result.get("guardrail_blocked"):
            return result.get("message", "Diblokir oleh Guardrail Anti-Boncos.")
        return f"Gagal menjalankan {tool_name}: {result.get('error', 'Terjadi kesalahan.')}"

    if tool_name == "get_menu_performance":
        s = result.get("summary", {})
        slow_list = ", ".join(s.get("slowest_menus", [])[:4]) or "-"
        return (
            f"Membaca {s.get('total_menus', 0)} menu (komisi {result.get('platform_fee_pct', 25):g}%): "
            f"{s.get('laris_count', 0)} LARIS, {s.get('sedang_count', 0)} SEDANG, "
            f"{s.get('sepi_count', 0)} SEPI ({slow_list}). "
            f"Rata-rata laba {format_rupiah(s.get('avg_net_profit', 0))}/porsi."
        )

    if tool_name == "simulate_promo_margin":
        return (
            f"Simulasi {result['menu_name']} diskon {result['discount_pct']:g}%: "
            f"harga jadi {format_rupiah(result['discounted_price'])}, "
            f"komisi {format_rupiah(result['platform_fee'])}, "
            f"laba bersih {format_rupiah(result['net_profit'])} "
            f"[{result['risk_status']}]. "
            f"Maks diskon aman: {result['max_safe_discount_pct']:g}%."
        )

    if tool_name == "simulate_bundle_margin":
        names = " + ".join(result.get("menu_names") or [])
        return (
            f"Simulasi paket {names} seharga {format_rupiah(result['bundle_price'])} "
            f"(hemat {result['bundle_discount_pct']:g}% dari {format_rupiah(result['normal_total_price'])}): "
            f"HPP {format_rupiah(result['total_hpp'])}, "
            f"komisi {format_rupiah(result['platform_fee'])}, "
            f"laba bersih {format_rupiah(result['net_profit'])} "
            f"[{result['risk_status']}]. "
            f"Min aman: {format_rupiah(result['min_safe_bundle_price'])}."
        )

    if tool_name == "propose_discount_promo":
        return result.get(
            "message",
            f"Draf diskon #{result.get('action_id')} masuk Antrean Persetujuan.",
        )

    if tool_name == "propose_bundle_promo":
        return result.get(
            "message",
            f"Draf bundling #{result.get('action_id')} masuk Antrean Persetujuan.",
        )

    return f"Tool {tool_name} selesai dieksekusi."


def _is_rate_limit_error(exc: Exception) -> bool:
    """Return True if an exception indicates a temporary Gemini API 429 / quota error."""
    lower = str(exc).lower()
    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return status_code == 429 or "429" in lower or "resource_exhausted" in lower or "quota" in lower


def _generate_with_retry(
    client: genai.Client,
    model_name: str,
    contents: list[Any],
    config: types.GenerateContentConfig,
) -> Any:
    """Call Gemini generate_content with 1 brief retry on transient 429 rate limits."""
    for attempt in range(RATE_LIMIT_MAX_RETRIES + 1):
        try:
            return client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
        except Exception as exc:
            if _is_rate_limit_error(exc) and attempt < RATE_LIMIT_MAX_RETRIES:
                logger.warning(
                    "Temporary Gemini 429/rate limit detected; retrying once after %ss",
                    RATE_LIMIT_RETRY_DELAY_SECONDS,
                )
                time.sleep(RATE_LIMIT_RETRY_DELAY_SECONDS)
                continue
            raise


def _classify_gemini_error(exc: Exception) -> tuple[str, str, int]:
    """Map Gemini SDK / network exceptions to friendly Indonesian error responses."""
    raw = str(exc)
    lower = raw.lower()
    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)

    if _is_rate_limit_error(exc):
        return (
            "RATE_LIMIT",
            (
                "Kuota atau batas permintaan (rate limit 429) Google Gemini API sedang penuh. "
                "Mohon tunggu sekitar 30–60 detik lalu coba jalankan ulang instruksi Anda."
            ),
            429,
        )

    if (
        status_code in (401, 403)
        or "api_key_invalid" in lower
        or "api key not valid" in lower
        or "permission_denied" in lower
        or "unauthenticated" in lower
    ):
        return (
            "INVALID_API_KEY",
            (
                "GEMINI_API_KEY tidak valid atau tidak memiliki izin akses model Gemini. "
                "Periksa kembali nilai GEMINI_API_KEY di file .env atau environment server."
            ),
            401,
        )

    if any(
        token in lower
        for token in (
            "connection",
            "timeout",
            "timed out",
            "network",
            "getaddrinfo",
            "unreachable",
            "dns",
            "ssl",
        )
    ):
        return (
            "NETWORK_ERROR",
            (
                "Koneksi ke server Google Gemini API gagal atau mengalami timeout. "
                "Pastikan koneksi internet aktif lalu coba kembali."
            ),
            503,
        )

    if status_code == 404 or "not found" in lower and "model" in lower:
        return (
            "MODEL_NOT_FOUND",
            (
                f"Model '{get_model_name()}' tidak tersedia pada akun API ini. "
                "Pastikan GEMINI_MODEL disetel ke 'gemini-3.5-flash-lite'."
            ),
            502,
        )

    return (
        "AGENT_ERROR",
        "Terjadi kendala saat berkomunikasi dengan Agen AI Gemini. Silakan coba lagi beberapa saat lagi.",
        502,
    )


def _extract_non_thought_text(parts: list[Any] | None) -> str:
    texts: list[str] = []
    for part in parts or []:
        if getattr(part, "thought", False):
            continue
        text = getattr(part, "text", None)
        if text:
            texts.append(text.strip())
    return "\n\n".join(t for t in texts if t).strip()


def run_agent(
    instruction: str,
    platform_fee_pct: float = 25.0,
    min_profit_target: int = 5000,
) -> dict[str, Any]:
    """Run the PromoGuard agent loop with native Gemini function calling and full trace."""
    clean_instruction = (instruction or "").strip()
    if not clean_instruction:
        return {
            "ok": False,
            "http_status": 400,
            "error_code": "EMPTY_INSTRUCTION",
            "error_message": "Instruksi tidak boleh kosong. Tulis tujuan promo atau pilih salah satu skenario demo.",
            "final_response": "",
            "trace": [],
        }

    if not is_gemini_configured():
        return {
            "ok": False,
            "http_status": 400,
            "error_code": "MISSING_API_KEY",
            "error_message": (
                "GEMINI_API_KEY belum dikonfigurasi. Salin file .env.example menjadi .env, "
                "isi dengan API key gratis dari Google AI Studio (https://aistudio.google.com/apikey), "
                "lalu restart server."
            ),
            "final_response": (
                "Agen AI belum dapat dijalankan karena **GEMINI_API_KEY** belum diatur pada server. "
                "Silakan tambahkan API key Google Gemini di file `.env` (atau environment variable), "
                "lalu jalankan ulang skenario demo ini."
            ),
            "trace": [],
        }

    fee_pct = max(0.0, min(95.0, float(platform_fee_pct)))
    min_target = max(0, int(round(float(min_profit_target))))
    model_name = get_model_name()

    user_prompt = (
        f"Instruksi Pemilik UMKM:\n{clean_instruction}\n\n"
        f"[Parameter Panel Aktif: Komisi Aplikasi = {fee_pct:g}%, "
        f"Target Laba Bersih Minimal = {format_rupiah(min_target)}]"
    )

    config = types.GenerateContentConfig(
        system_instruction=_build_system_instruction(fee_pct, min_target),
        tools=[types.Tool(function_declarations=TOOL_DECLARATIONS)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.2,
    )

    contents: list[Any] = [
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=user_prompt)],
        )
    ]

    trace: list[dict[str, Any]] = []
    step_number = 0
    final_response = ""

    try:
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"].strip())

        for _iteration in range(MAX_ITERATIONS):
            response = _generate_with_retry(
                client=client,
                model_name=model_name,
                contents=contents,
                config=config,
            )

            candidates = getattr(response, "candidates", None) or []
            if not candidates or not candidates[0].content:
                final_response = (
                    "Agen tidak menerima respons dari model. Silakan coba jalankan ulang instruksi Anda."
                )
                break

            model_content = candidates[0].content
            contents.append(model_content)

            parts = list(model_content.parts or [])
            fn_calls = [
                part.function_call for part in parts if getattr(part, "function_call", None) is not None
            ]
            turn_text = _extract_non_thought_text(parts)

            if not fn_calls:
                final_response = turn_text or (
                    "Analisis selesai. Silakan tinjau Antrean Persetujuan Pemilik untuk keputusan akhir."
                )
                step_number += 1
                trace.append(
                    {
                        "step_number": step_number,
                        "type": "FINAL_RESPONSE",
                        "tool_name": None,
                        "arguments": {},
                        "result_summary": (
                            "Agen menyelesaikan analisis dan menyajikan rekomendasi akhir. "
                            "Harga katalog tetap aman sampai Anda menyetujuinya di Antrean Persetujuan Pemilik."
                        ),
                    }
                )
                break

            response_parts: list[types.Part] = []
            for idx, fn_call in enumerate(fn_calls):
                tool_name = fn_call.name or ""
                raw_args = dict(fn_call.args) if fn_call.args else {}
                tool_fn = TOOL_REGISTRY.get(tool_name)

                if tool_fn is None:
                    tool_result: dict[str, Any] = {
                        "ok": False,
                        "guardrail_blocked": False,
                        "error": f"Tool '{tool_name}' tidak dikenali atau tidak diizinkan.",
                    }
                else:
                    try:
                        tool_result = tool_fn(**raw_args)
                    except TypeError as exc:
                        tool_result = {
                            "ok": False,
                            "guardrail_blocked": False,
                            "error": f"Argumen tidak sesuai untuk {tool_name}: {exc}",
                        }
                    except Exception:
                        logger.exception("Unexpected error executing tool %s", tool_name)
                        tool_result = {
                            "ok": False,
                            "guardrail_blocked": False,
                            "error": f"Terjadi kesalahan internal saat menjalankan {tool_name}.",
                        }

                step_number += 1
                step_type = "GUARDRAIL_BLOCK" if tool_result.get("guardrail_blocked") else "TOOL_CALL"
                trace.append(
                    {
                        "step_number": step_number,
                        "type": step_type,
                        "tool_name": tool_name,
                        "arguments": raw_args,
                        "result_summary": _summarize_tool_result(tool_name, raw_args, tool_result),
                        "agent_note": turn_text if (idx == 0 and turn_text) else "",
                        "result": tool_result,
                    }
                )

                response_parts.append(
                    types.Part.from_function_response(
                        name=tool_name,
                        response=tool_result,
                    )
                )

            contents.append(types.Content(role="user", parts=response_parts))
        else:
            step_number += 1
            final_response = (
                f"Agen mencapai batas maksimum {MAX_ITERATIONS} langkah analisis. "
                "Sebagian draf yang sudah lolos proteksi anti-boncos mungkin sudah masuk ke "
                "**Antrean Persetujuan Pemilik**. Harga katalog belum berubah sebelum Anda menyetujuinya."
            )
            trace.append(
                {
                    "step_number": step_number,
                    "type": "FINAL_RESPONSE",
                    "tool_name": None,
                    "arguments": {},
                    "result_summary": (
                        f"Batas {MAX_ITERATIONS} langkah tercapai; ringkasan sementara tersedia di Antrean Persetujuan Pemilik."
                    ),
                }
            )

        return {
            "ok": True,
            "http_status": 200,
            "model": model_name,
            "final_response": final_response,
            "trace": trace,
        }

    except Exception as exc:
        logger.exception("Gemini agent execution failed")
        error_code, error_message, http_status = _classify_gemini_error(exc)
        return {
            "ok": False,
            "http_status": http_status,
            "error_code": error_code,
            "error_message": error_message,
            "final_response": error_message,
            "trace": trace,
        }
