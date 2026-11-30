export interface TransactionItem {
  id: string;
  date: string;
  desc: string;
  doc?: string;
  val: number;
  saldo: number;
  category: string;
  pedido?: string | null;
}

export interface ConciliatedItem {
  tipo: string;
  data_gfsis: string;
  data_banco: string;
  valor: number;
  desc_gfsis: string;
  desc_banco: string;
}

export interface ReconciliationResponse {
  resumo: {
    empresa?: string | null;
    gfsis_saldo_inicial: number;
    gfsis_saldo_final: number;
    banco_saldo_inicial: number;
    banco_saldo_final: number;
    gfsis_entradas: number;
    banco_entradas: number;
    dif_entradas: number;
    gfsis_saidas: number;
    banco_saidas: number;
    dif_saidas: number;
    gfsis_tarifas_capital: number;
    banco_tarifas_capital: number;
    dif_tarifas_capital: number;
    ignore_tariffs: boolean;
    total_conciliados: number;
    total_pendentes_gfsis: number;
    total_pendentes_banco: number;
  };
  conciliados: ConciliatedItem[];
  pendentes_gfsis: TransactionItem[];
  pendentes_banco: TransactionItem[];
  tarifas: {
    gfsis: TransactionItem[];
    banco_qtd: number;
    banco_total: number;
  };
}