import gc
import io
import re
import unicodedata
from datetime import datetime
from typing import Any
from pypdf import PdfReader


COMPANY_SUFFIX_RE = re.compile(
    r"\b(?:LTDA|S/?A|EIRELI|ME|EPP|S\.A\.|LTDA\.)\b",
    re.IGNORECASE,
)

HEADER_NOISE_RE = re.compile(
    r"^(?:EXTRATO|CONTA|AGENCIA|AGÊNCIA|PERIODO|PERÍODO|DATA|SALDO|LANCAMENTOS|LANÇAMENTOS|GFSIS|SICREDI|COOPERATIVA|CPF|CNPJ|FOLHA|PAGINA|PÁGINA)\b",
    re.IGNORECASE,
)

AMOUNT_TOKEN = r"[+-]?\s*\d{1,3}(?:\.\d{3})*,\d{2}(?:\s*[CD-])?"
TWO_AMOUNTS_END_RE = re.compile(rf"({AMOUNT_TOKEN})\s+({AMOUNT_TOKEN})\s*$")
ONE_AMOUNT_END_RE = re.compile(rf"({AMOUNT_TOKEN})\s*$")


def extract_company_name(lines: list[str], stop_markers: tuple[str, ...]) -> str | None:
    candidates: list[str] = []

    for line in lines[:25]:
        s = " ".join(line.replace("\x0c", " ").strip().split())
        if not s:
            continue
        if any(s.upper().startswith(m.upper()) for m in stop_markers):
            break
        if HEADER_NOISE_RE.match(s):
            continue
        if re.fullmatch(r"[\d./,\-\s]+", s):
            continue

        m_label = re.match(
            r"^(?:CLIENTE|TITULAR|EMPRESA|RAZAO SOCIAL|RAZÃO SOCIAL)\s*[:\-]\s*(.+)$",
            s,
            re.IGNORECASE,
        )
        if m_label:
            val = m_label.group(1).strip(" -|")
            if len(val) >= 3:
                return val

        if COMPANY_SUFFIX_RE.search(s):
            cleaned = re.split(
                r"\bCNPJ\b|\bCPF\b|\bCONTA\b|\bAG[ÊE]NCIA\b",
                s,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0].strip(" -|")
            if len(cleaned) >= 3:
                return cleaned

        candidates.append(s)

    for c in candidates:
        if len(c) >= 5 and not re.search(
            r"\b(?:PIX|TED|DOC|TARIFA|LIQ\.COBRANCA)\b", c, re.IGNORECASE
        ):
            return c

    return None


def parse_brl(val_str: str) -> float:
    cleaned = val_str.replace(" ", "").strip().upper()
    negative = False

    if cleaned.startswith("-"):
        negative = True
        cleaned = cleaned[1:]
    elif cleaned.startswith("+"):
        cleaned = cleaned[1:]

    if cleaned.endswith("-"):
        negative = True
        cleaned = cleaned[:-1]
    elif cleaned.endswith("D"):
        negative = True
        cleaned = cleaned[:-1]
    elif cleaned.endswith("C"):
        cleaned = cleaned[:-1]

    num = round(float(cleaned.replace(".", "").replace(",", ".")), 2)
    return -num if negative else num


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


def _normalize_gfsis_date(raw_date: str) -> str:
    if len(raw_date) == 8:
        return f"{raw_date[:6]}20{raw_date[6:]}"
    return raw_date


def _is_gfsis_noise_line(s: str) -> bool:
    u = s.upper()
    if u in ("HISTÓRICO", "HISTORICO", "VALOR", "SALDO", "DATA"):
        return True
    if u.startswith(
        (
            "EXTRATO DE CONTA",
            "CONTA:",
            "PERÍODO:",
            "PERIODO:",
            "DATA ",
            "GFSIS - SISTEMA",
            "EMITIDO EM",
            "PÁGINA",
            "PAGINA",
        )
    ):
        return True
    return False


def parse_gfsis_pdf(file_bytes: bytes) -> dict[str, Any]:
    lines = extract_pdf_lines(file_bytes)
    empresa_gfsis = extract_company_name(
        lines,
        stop_markers=(
            "Extrato de conta",
            "Conta:",
            "Período:",
            "Periodo:",
            "Data ",
            "SALDO INICIAL",
        ),
    )

    rows: list[dict[str, Any]] = []
    current_date: str | None = None
    desc_parts: list[str] = []
    saldo_inicial = 0.0
    saldo_final = 0.0

    for raw_line in lines:
        line = raw_line.replace("\x0c", " ")
        s = " ".join(line.strip().split())
        if not s or _is_gfsis_noise_line(s):
            continue

        m_date = re.match(r"^(\d{2}/\d{2}/\d{2,4})\s*(.*)$", s)
        if m_date:
            current_date = _normalize_gfsis_date(m_date.group(1))
            desc_parts = []
            rest = m_date.group(2).strip()
            if rest:
                m_two = TWO_AMOUNTS_END_RE.search(rest)
                if m_two:
                    desc = rest[: m_two.start()].strip()
                    if desc:
                        desc_parts.append(desc)
                    rows.append(
                        {
                            "date": current_date,
                            "desc": " ".join(desc_parts),
                            "val": parse_brl(m_two.group(1)),
                            "saldo": parse_brl(m_two.group(2)),
                        }
                    )
                    desc_parts = []
                else:
                    m_one = ONE_AMOUNT_END_RE.search(rest)
                    if m_one and rest[: m_one.start()].strip():
                        desc = rest[: m_one.start()].strip()
                        rows.append(
                            {
                                "date": current_date,
                                "desc": desc,
                                "val": parse_brl(m_one.group(1)),
                                "saldo": rows[-1]["saldo"] if rows else 0.0,
                            }
                        )
                        desc_parts = []
                    else:
                        desc_parts.append(rest)
        else:
            if not current_date:
                continue

            m_two = TWO_AMOUNTS_END_RE.search(s)
            if m_two:
                desc = s[: m_two.start()].strip()
                if desc:
                    desc_parts.append(desc)
                rows.append(
                    {
                        "date": current_date,
                        "desc": " ".join(desc_parts),
                        "val": parse_brl(m_two.group(1)),
                        "saldo": parse_brl(m_two.group(2)),
                    }
                )
                desc_parts = []
            elif desc_parts:
                desc_parts.append(s)
            elif rows:
                # Linha de continuação após os valores já terem sido lidos na linha anterior
                rows[-1]["desc"] = f"{rows[-1]['desc']} {s}".strip()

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
        "empresa": empresa_gfsis,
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
    empresa_banco = extract_company_name(
        lines,
        stop_markers=(
            "SALDO ANTERIOR",
            "Lançamentos Futuros",
            "Lancamentos Futuros",
            "Data  Histórico",
            "Data Histórico",
        ),
    )

    transactions: list[dict[str, Any]] = []
    saldo_anterior = 0.0
    in_future = False

    for raw_line in lines:
        s = " ".join(raw_line.replace("\x0c", " ").strip().split())
        if not s:
            continue
        if s.startswith(("Lançamentos Futuros", "Lancamentos Futuros")):
            in_future = True
            continue
        if in_future:
            continue
        if "SALDO ANTERIOR" in s.upper():
            m = ONE_AMOUNT_END_RE.search(s)
            if m:
                saldo_anterior = parse_brl(m.group(1))
            continue

        m_row = re.match(
            rf"^(\d{{2}}/\d{{2}}/\d{{4}})\s+(.*?)\s+({AMOUNT_TOKEN})\s+({AMOUNT_TOKEN})\s*$",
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
        "empresa": empresa_banco,
        "saldo_inicial": saldo_anterior,
        "saldo_final": saldo_final,
        "transactions": transactions,
    }