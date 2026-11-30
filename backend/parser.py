import gc
import io
import re
import unicodedata
from datetime import datetime
from typing import Any
from pypdf import PdfReader


def parse_brl(val_str: str) -> float:
    return round(float(val_str.replace(".", "").replace(",", ".")), 2)


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ASCII", "ignore").decode("ASCII").upper()
    text = re.sub(r"[^A-Z0-9\s]", " ", text)
    return " ".join(text.split())


def parse_date_obj(date_str: str) -> datetime:
    return datetime.strptime(date_str, "%d/%m/%Y")


def extract_pdf_lines(file_bytes: bytes) -> list[str]:
    lines: list[str] = []
    stream = io.BytesIO(file_bytes)
    reader = PdfReader(stream)
    for page in reader.pages:
        text = page.extract_text(extraction_mode="layout") or ""
        lines.extend(text.splitlines())
    del reader
    stream.close()
    gc.collect()
    return lines


def parse_gfsis_pdf(file_bytes: bytes) -> dict[str, Any]:
    lines = extract_pdf_lines(file_bytes)
    rows: list[dict[str, Any]] = []
    current_date: str | None = None
    desc_parts: list[str] = []
    saldo_inicial = 0.0
    saldo_final = 0.0

    for line in lines:
        m_date = re.match(r"^\s*(\d{2}/\d{2}/\d{2})\s*(.*)$", line)
        if m_date:
            raw_date = m_date.group(1)
            current_date = f"{raw_date[:6]}20{raw_date[6:]}"
            rest = m_date.group(2).strip()
            if rest:
                m_vals = re.search(
                    r"(-?\d{1,3}(?:\.\d{3})*,\d{2})\s+(-?\d{1,3}(?:\.\d{3})*,\d{2})\s*$",
                    rest,
                )
                if m_vals:
                    desc = rest[: m_vals.start()].strip()
                    if desc:
                        desc_parts.append(desc)
                    rows.append(
                        {
                            "date": current_date,
                            "desc": " ".join(desc_parts),
                            "val": parse_brl(m_vals.group(1)),
                            "saldo": parse_brl(m_vals.group(2)),
                        }
                    )
                    desc_parts = []
                else:
                    desc_parts.append(rest)
        else:
            s = line.strip()
            if (
                not s
                or s.startswith(("Extrato de conta", "Conta:", "Período:", "Data ", "GFSIS - Sistema"))
                or s == "\x0c"
            ):
                continue
            m_vals = re.search(
                r"(-?\d{1,3}(?:\.\d{3})*,\d{2})\s+(-?\d{1,3}(?:\.\d{3})*,\d{2})\s*$",
                s,
            )
            if m_vals and current_date:
                desc = s[: m_vals.start()].strip()
                if desc:
                    desc_parts.append(desc)
                rows.append(
                    {
                        "date": current_date,
                        "desc": " ".join(desc_parts),
                        "val": parse_brl(m_vals.group(1)),
                        "saldo": parse_brl(m_vals.group(2)),
                    }
                )
                desc_parts = []
            else:
                desc_parts.append(s)

    transactions: list[dict[str, Any]] = []
    for r in rows:
        if "SALDO INICIAL" in r["desc"].upper():
            saldo_inicial = r["saldo"]
            continue

        desc_upper = r["desc"].upper()
        is_tariff = "BANCO SICRED" in desc_upper and any(
            k in desc_upper
            for k in (
                "CESTA",
                "LIQUIDAÇÃO DE",
                "LIQUIDACAO DE",
                "BAIXA DE",
                "MANUTENÇÃO DE",
                "MANUTENCAO DE",
            )
        )
        is_capital = "INTEGR.CAPITAL" in desc_upper

        pedido_match = re.search(r"pedido:\s*(\d+)", r["desc"], re.IGNORECASE)
        pix_group_match = re.search(
            r"PIX DE\s+(\d{1,3}(?:\.\d{3})*,\d{2})\s+([^/]+)", r["desc"], re.IGNORECASE
        )

        transactions.append(
            {
                "id": f"G-{len(transactions) + 1}",
                "date": r["date"],
                "desc": r["desc"],
                "val": r["val"],
                "saldo": r["saldo"],
                "norm": normalize_text(r["desc"]),
                "category": "TARIFA" if is_tariff else ("CAPITAL" if is_capital else "OPERACIONAL"),
                "pedido": pedido_match.group(1) if pedido_match else None,
                "pix_group_total": parse_brl(pix_group_match.group(1)) if pix_group_match else None,
                "pix_group_payer": normalize_text(pix_group_match.group(2))
                if pix_group_match
                else None,
            }
        )

    if rows:
        saldo_final = rows[-1]["saldo"]

    return {
        "saldo_inicial": saldo_inicial,
        "saldo_final": saldo_final,
        "transactions": transactions,
    }


def classify_banco_row(desc: str, doc: str) -> str:
    d = desc.upper()
    if d.startswith(("TARIFA", "MANUTENCAO DE TITULOS")) or "CESTA" in d:
        return "TARIFA"
    if (
        "APLICACAO FINANCEIRA" in d
        or "RESG.APLIC" in d
        or "RESGATE APLICACAO" in d
        or doc == "CAPTACAO"
    ):
        return "APLICACAO_RESGATE"
    if "SOBRAS" in d or "AVISO PREVIO" in d:
        return "SOBRAS"
    if "INTEGR.CAPITAL" in d:
        return "CAPITAL"
    if d.startswith("LIQ.COBRANCA"):
        return "LIQ_COBRANCA"
    if "PIX" in d:
        return "PIX"
    return "OUTROS"


def parse_banco_pdf(file_bytes: bytes) -> dict[str, Any]:
    lines = extract_pdf_lines(file_bytes)
    transactions: list[dict[str, Any]] = []
    saldo_anterior = 0.0
    in_future = False

    for line in lines:
        s = line.strip()
        if not s:
            continue
        if s.startswith("Lançamentos Futuros"):
            in_future = True
            continue
        if in_future:
            continue
        if "SALDO ANTERIOR" in s:
            m = re.search(r"(-?\d{1,3}(?:\.\d{3})*,\d{2})\s*$", s)
            if m:
                saldo_anterior = parse_brl(m.group(1))
            continue

        m_row = re.match(
            r"^(\d{2}/\d{2}/\d{4})\s+(.*?)\s+(-?\d{1,3}(?:\.\d{3})*,\d{2})\s+(-?\d{1,3}(?:\.\d{3})*,\d{2})\s*$",
            s,
        )
        if m_row:
            dt = m_row.group(1)
            mid = m_row.group(2).strip()
            val = parse_brl(m_row.group(3))
            saldo = parse_brl(m_row.group(4))
            parts = mid.rsplit(None, 1)
            desc, doc = (parts[0], parts[1]) if len(parts) == 2 else (mid, "")
            cat = classify_banco_row(desc, doc)

            transactions.append(
                {
                    "id": f"B-{len(transactions) + 1}",
                    "date": dt,
                    "desc": desc,
                    "doc": doc,
                    "val": val,
                    "saldo": saldo,
                    "norm": normalize_text(desc),
                    "category": cat,
                }
            )

    saldo_final = transactions[-1]["saldo"] if transactions else saldo_anterior
    return {
        "saldo_inicial": saldo_anterior,
        "saldo_final": saldo_final,
        "transactions": transactions,
    }