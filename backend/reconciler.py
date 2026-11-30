from collections import defaultdict
from typing import Any
from parser import normalize_text, parse_date_obj

STOPWORDS = {
    "LTDA", "REF", "PEDIDO", "AO", "DE", "DA", "DO", "DOS", "DAS", "PARA", "COM",
    "PAGAMENTO", "LIQ", "COBRANCA", "SIMPLES", "PIX", "RECEBIMENTO", "LIQUIDACAO",
    "BOLETO", "ACC", "EIRELI", "ME", "EPP",
}


def token_overlap_score(g_desc: str, b_desc: str) -> int:
    g_part = g_desc.split("/")[-1] if "/" in g_desc else g_desc
    g_tokens = {w for w in normalize_text(g_part).split() if len(w) >= 3 and w not in STOPWORDS}
    b_tokens = {w for w in normalize_text(b_desc).split() if len(w) >= 3 and w not in STOPWORDS}
    if not g_tokens or not b_tokens:
        return 0

    score = 0
    for gt in g_tokens:
        for bt in b_tokens:
            if gt == bt or (len(bt) >= 4 and gt.startswith(bt)) or (len(gt) >= 4 and bt.startswith(gt)):
                score += 1
                break
    return score


def reconcile_statements(
    gfsis_data: dict[str, Any],
    banco_data: dict[str, Any],
    ignore_tariffs: bool = False,
) -> dict[str, Any]:
    g_all = gfsis_data["transactions"]
    b_all = banco_data["transactions"]

    # Separa tarifas, integralização e movimentações internas automáticas do banco
    g_tariffs = [t for t in g_all if t["category"] in ("TARIFA", "CAPITAL")]
    b_tariffs = [t for t in b_all if t["category"] in ("TARIFA", "CAPITAL")]
    b_internal = [t for t in b_all if t["category"] in ("APLICACAO_RESGATE", "SOBRAS")]

    g_op = [t for t in g_all if t["category"] == "OPERACIONAL"]
    b_op = [t for t in b_all if t["category"] not in ("TARIFA", "CAPITAL", "APLICACAO_RESGATE", "SOBRAS")]

    matched_g: set[str] = set()
    matched_b: set[str] = set()
    conciliados: list[dict[str, Any]] = []

    # Etapa 1: Conciliação de PIX Agrupado (1 crédito no Banco = N pedidos no GFSIS na mesma data)
    grouped_candidates: dict[tuple[str, float, str], list[dict[str, Any]]] = defaultdict(list)
    for g in g_op:
        if g["val"] > 0 and g["pix_group_total"] and g["pix_group_payer"]:
            grouped_candidates[(g["date"], g["pix_group_total"], g["pix_group_payer"])].append(g)

    for (dt, total_val, payer), group_items in grouped_candidates.items():
        if len(group_items) > 1 and round(sum(x["val"] for x in group_items), 2) == total_val:
            for b in b_op:
                if b["id"] in matched_b:
                    continue
                if b["date"] == dt and b["val"] == total_val and token_overlap_score(payer, b["desc"]) >= 1:
                    matched_b.add(b["id"])
                    for g in group_items:
                        matched_g.add(g["id"])
                    conciliados.append(
                        {
                            "tipo": "PIX Agrupado (1 para N)",
                            "data_gfsis": dt,
                            "data_banco": b["date"],
                            "valor": total_val,
                            "desc_gfsis": f"{len(group_items)} pedidos agrupados ({payer})",
                            "desc_banco": b["desc"],
                            "itens_gfsis": group_items,
                        }
                    )
                    break

    # Etapa 2: Mesma data + Mesmo valor + Nome compatível
    for g in g_op:
        if g["id"] in matched_g:
            continue
        best_b = None
        best_score = 0
        for b in b_op:
            if b["id"] in matched_b:
                continue
            if b["date"] == g["date"] and b["val"] == g["val"]:
                sc = token_overlap_score(g["desc"], b["desc"])
                if sc > best_score:
                    best_score = sc
                    best_b = b
        if best_b and best_score >= 1:
            matched_g.add(g["id"])
            matched_b.add(best_b["id"])
            conciliados.append(
                {
                    "tipo": "Exato (Data + Valor + Nome)",
                    "data_gfsis": g["date"],
                    "data_banco": best_b["date"],
                    "valor": g["val"],
                    "desc_gfsis": g["desc"],
                    "desc_banco": best_b["desc"],
                }
            )

    # Etapa 3: Mesma data + Mesmo valor (quando o nome no boleto é do sócio/terceiro)
    for g in g_op:
        if g["id"] in matched_g:
            continue
        for b in b_op:
            if b["id"] in matched_b:
                continue
            if b["date"] == g["date"] and b["val"] == g["val"]:
                matched_g.add(g["id"])
                matched_b.add(b["id"])
                conciliados.append(
                    {
                        "tipo": "Exato (Data + Valor)",
                        "data_gfsis": g["date"],
                        "data_banco": b["date"],
                        "valor": g["val"],
                        "desc_gfsis": g["desc"],
                        "desc_banco": b["desc"],
                    }
                )
                break

    # Etapa 4: Diferença de data (até 5 dias - compensação / fim de semana) + Mesmo valor + Nome compatível
    for g in g_op:
        if g["id"] in matched_g:
            continue
        g_dt = parse_date_obj(g["date"])
        best_b = None
        best_score = 0
        min_days = 999
        for b in b_op:
            if b["id"] in matched_b:
                continue
            if b["val"] == g["val"]:
                sc = token_overlap_score(g["desc"], b["desc"])
                days_diff = abs((parse_date_obj(b["date"]) - g_dt).days)
                if sc >= 1 and days_diff <= 5 and (sc > best_score or (sc == best_score and days_diff < min_days)):
                    best_score = sc
                    min_days = days_diff
                    best_b = b
        if best_b:
            matched_g.add(g["id"])
            matched_b.add(best_b["id"])
            conciliados.append(
                {
                    "tipo": "Data Divergente (Compensação/FDS)",
                    "data_gfsis": g["date"],
                    "data_banco": best_b["date"],
                    "valor": g["val"],
                    "desc_gfsis": g["desc"],
                    "desc_banco": best_b["desc"],
                }
            )

    # Etapa 4b: Mesmo valor em até 3 dias (sem exigir nome compatível)
    for g in g_op:
        if g["id"] in matched_g:
            continue
        g_dt = parse_date_obj(g["date"])
        best_b = None
        min_days = 999
        for b in b_op:
            if b["id"] in matched_b:
                continue
            if b["val"] == g["val"]:
                days_diff = abs((parse_date_obj(b["date"]) - g_dt).days)
                if days_diff <= 3 and days_diff < min_days:
                    min_days = days_diff
                    best_b = b
        if best_b:
            matched_g.add(g["id"])
            matched_b.add(best_b["id"])
            conciliados.append(
                {
                    "tipo": "Data Divergente (Até 3 dias)",
                    "data_gfsis": g["date"],
                    "data_banco": best_b["date"],
                    "valor": g["val"],
                    "desc_gfsis": g["desc"],
                    "desc_banco": best_b["desc"],
                }
            )

    # Etapa 4c: Pior cenário (4 a 5 dias com fim de semana) + Mesmo valor único na janela
    for g in g_op:
        if g["id"] in matched_g:
            continue
        g_dt = parse_date_obj(g["date"])
        candidates_b = []
        for b in b_op:
            if b["id"] in matched_b:
                continue
            if b["val"] == g["val"]:
                days_diff = abs((parse_date_obj(b["date"]) - g_dt).days)
                if 4 <= days_diff <= 5:
                    candidates_b.append((days_diff, b))
        if len(candidates_b) == 1:
            _, best_b = candidates_b[0]
            matched_g.add(g["id"])
            matched_b.add(best_b["id"])
            conciliados.append(
                {
                    "tipo": "Data Divergente (FDS/4-5 dias)",
                    "data_gfsis": g["date"],
                    "data_banco": best_b["date"],
                    "valor": g["val"],
                    "desc_gfsis": g["desc"],
                    "desc_banco": best_b["desc"],
                }
            )

    pendentes_gfsis = [g for g in g_op if g["id"] not in matched_g]
    pendentes_banco = [b for b in b_op if b["id"] not in matched_b]

    # Métricas consolidadas
    g_entradas = round(sum(t["val"] for t in g_op if t["val"] > 0), 2)
    g_saidas = round(sum(t["val"] for t in g_op if t["val"] < 0), 2)
    b_entradas = round(sum(t["val"] for t in b_op if t["val"] > 0), 2)
    b_saidas = round(sum(t["val"] for t in b_op if t["val"] < 0), 2)

    g_tarifas_total = round(sum(t["val"] for t in g_tariffs), 2)
    b_tarifas_total = round(sum(t["val"] for t in b_tariffs), 2)

    empresa_detectada = (
        banco_data.get("empresa")
        or gfsis_data.get("empresa")
        or "Ceará Web Soluções Digitais Ltda."
    )

    return {
        "resumo": {
            "empresa": empresa_detectada,
            "gfsis_saldo_inicial": gfsis_data["saldo_inicial"],
            "gfsis_saldo_final": gfsis_data["saldo_final"],
            "banco_saldo_inicial": banco_data["saldo_inicial"],
            "banco_saldo_final": banco_data["saldo_final"],
            "gfsis_entradas": g_entradas,
            "banco_entradas": b_entradas,
            "dif_entradas": round(g_entradas - b_entradas, 2),
            "gfsis_saidas": g_saidas,
            "banco_saidas": b_saidas,
            "dif_saidas": round(g_saidas - b_saidas, 2),
            "gfsis_tarifas_capital": g_tarifas_total,
            "banco_tarifas_capital": b_tarifas_total,
            "dif_tarifas_capital": round(g_tarifas_total - b_tarifas_total, 2),
            "ignore_tariffs": ignore_tariffs,
            "total_conciliados": len(conciliados),
            "total_pendentes_gfsis": len(pendentes_gfsis),
            "total_pendentes_banco": len(pendentes_banco),
        },
        "conciliados": conciliados,
        "pendentes_gfsis": pendentes_gfsis,
        "pendentes_banco": pendentes_banco,
        "tarifas": {
            "gfsis": g_tariffs,
            "banco_qtd": len(b_tariffs),
            "banco_total": b_tarifas_total,
        },
        "movimentacoes_automaticas_banco": b_internal,
    }