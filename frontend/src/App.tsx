import React, { useMemo, useState } from 'react';
import {
  FileUp,
  Download,
  Search,
  ArrowLeftRight,
  Loader2,
} from 'lucide-react';
import { type ReconciliationResponse } from './types';

type TabKey =
  | 'comparacao'
  | 'so_no_banco'
  | 'so_no_gfsis'
  | 'batendo'
  | 'tarifas';

type OriginFilter = 'TODOS' | 'BANCO' | 'GFSIS' | 'AMBOS';

interface UnifiedRow {
  id: string;
  statusCsv: string;
  origem: 'BANCO' | 'GFSIS' | 'AMBOS';
  diagnostico: string;
  dataGfsis: string;
  dataBanco: string;
  valor: number;
  descGfsis: string;
  descBanco: string;
}

const formatBRL = (val: number) =>
  val.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });

export default function App() {
  const [gfsisFile, setGfsisFile] = useState<File | null>(null);
  const [bancoFile, setBancoFile] = useState<File | null>(null);
  const [ignoreTariffs, setIgnoreTariffs] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<ReconciliationResponse | null>(null);

  const [activeTab, setActiveTab] = useState<TabKey>('comparacao');
  const [originFilter, setOriginFilter] = useState<OriginFilter>('TODOS');
  const [statusFilter, setStatusFilter] = useState<string>('TODOS');
  const [searchTerm, setSearchTerm] = useState<string>('');
  const [flowFilter, setFlowFilter] = useState<'TODOS' | 'ENTRADAS' | 'SAIDAS'>('TODOS');

  const handleReset = () => {
    setGfsisFile(null);
    setBancoFile(null);
    setData(null);
    setError(null);
    setActiveTab('comparacao');
    setOriginFilter('TODOS');
    setStatusFilter('TODOS');
    setFlowFilter('TODOS');
    setSearchTerm('');
  };

  const handleReconcile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!gfsisFile || !bancoFile) {
      setError('Selecione os dois arquivos PDF (GFSIS e Banco Sicredi).');
      return;
    }

    setLoading(true);
    setError(null);

    try {
      const formData = new FormData();
      formData.append('gfsis_pdf', gfsisFile);
      formData.append('banco_pdf', bancoFile);
      formData.append('ignore_tariffs', String(ignoreTariffs));

      const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000';
      const response = await fetch(`${apiUrl}/api/conciliar`, {
        method: 'POST',
        body: formData,
      });

      if (!response.ok) {
        throw new Error('Falha ao processar os extratos PDF.');
      }

      const json: ReconciliationResponse = await response.json();
      setData(json);
      setActiveTab('comparacao');
      setOriginFilter('TODOS');
      setStatusFilter('TODOS');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Erro inesperado.');
    } finally {
      setLoading(false);
    }
  };

  // Monta a mesma estrutura unificada do CSV:
  // - pendentes_banco -> origem BANCO (esta no Banco, pendente no GFSIS)
  // - pendentes_gfsis -> origem GFSIS (esta no GFSIS, pendente no Banco)
  // - conciliados     -> origem AMBOS (consta nos dois)
  const unifiedRows = useMemo<UnifiedRow[]>(() => {
    if (!data) return [];

    const rows: UnifiedRow[] = [];

    data.pendentes_banco.forEach((b) => {
      rows.push({
        id: `b-${b.id}`,
        statusCsv: 'PENDENTE NO GFSIS',
        origem: 'BANCO',
        diagnostico: 'Só no Banco (não consta no GFSIS)',
        dataGfsis: '',
        dataBanco: b.date,
        valor: b.val,
        descGfsis: 'Não consta no GFSIS',
        descBanco: b.desc,
      });
    });

    data.pendentes_gfsis.forEach((g) => {
      rows.push({
        id: `g-${g.id}`,
        statusCsv: 'PENDENTE NO BANCO',
        origem: 'GFSIS',
        diagnostico: 'Só no GFSIS (não consta no Banco)',
        dataGfsis: g.date,
        dataBanco: '',
        valor: g.val,
        descGfsis: g.desc,
        descBanco: 'Não consta no Banco',
      });
    });

    data.conciliados.forEach((c, idx) => {
      const statusUpper = c.tipo.toUpperCase();
      rows.push({
        id: `c-${idx}-${c.data_gfsis}-${c.valor}`,
        statusCsv: statusUpper,
        origem: 'AMBOS',
        diagnostico: statusUpper.includes('DIVERGENTE')
          ? 'Batendo nos dois (datas diferentes)'
          : 'Batendo nos dois',
        dataGfsis: c.data_gfsis,
        dataBanco: c.data_banco,
        valor: c.valor,
        descGfsis: c.desc_gfsis,
        descBanco: c.desc_banco,
      });
    });

    return rows;
  }, [data]);

  const statusOptions = useMemo(() => {
    const set = new Set<string>();
    unifiedRows.forEach((r) => set.add(r.statusCsv));
    return Array.from(set).sort();
  }, [unifiedRows]);

  const filteredRows = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();

    return unifiedRows.filter((row) => {
      if (activeTab === 'so_no_banco' && row.origem !== 'BANCO') return false;
      if (activeTab === 'so_no_gfsis' && row.origem !== 'GFSIS') return false;
      if (activeTab === 'batendo' && row.origem !== 'AMBOS') return false;

      if (activeTab === 'comparacao') {
        if (originFilter !== 'TODOS' && row.origem !== originFilter) return false;
        if (statusFilter !== 'TODOS' && row.statusCsv !== statusFilter) return false;
      }

      if (flowFilter === 'ENTRADAS' && row.valor <= 0) return false;
      if (flowFilter === 'SAIDAS' && row.valor >= 0) return false;

      if (q) {
        const hay =
          `${row.statusCsv} ${row.origem} ${row.diagnostico} ${row.dataGfsis} ${row.dataBanco} ${row.descGfsis} ${row.descBanco}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }

      return true;
    });
  }, [unifiedRows, activeTab, originFilter, statusFilter, flowFilter, searchTerm]);

  const exportCsv = () => {
    if (!data) return;
    const rows: string[][] = [
      [
        'Status',
        'Origem',
        'Diagnostico',
        'Data GFSIS',
        'Data Banco',
        'Valor',
        'Descricao GFSIS',
        'Descricao Banco',
      ],
    ];

    unifiedRows.forEach((r) =>
      rows.push([
        r.statusCsv,
        r.origem,
        r.diagnostico,
        r.dataGfsis,
        r.dataBanco,
        r.valor.toFixed(2),
        r.origem === 'BANCO' ? '' : r.descGfsis,
        r.origem === 'GFSIS' ? '' : r.descBanco,
      ])
    );

    const csvContent =
      'data:text/csv;charset=utf-8,\uFEFF' +
      rows.map((r) => r.map((cell) => `"${cell.replace(/"/g, '""')}"`).join(';')).join('\n');

    const link = document.createElement('a');
    link.href = encodeURI(csvContent);
    link.download = 'conciliacao-sicredi-gfsis.csv';
    link.click();
  };

  const empresaAtiva =
    data?.resumo?.empresa?.trim() || 'Ceará Web Soluções Digitais Ltda.';

  const countBanco = data?.pendentes_banco.length ?? 0;
  const countGfsis = data?.pendentes_gfsis.length ?? 0;
  const countAmbos = data?.conciliados.length ?? 0;
  const countTotal = unifiedRows.length;

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-emerald-600 text-white">
              <ArrowLeftRight className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-semibold text-slate-900">
                Conciliação Bancária GFSIS × Sicredi
              </h1>
              <p className="text-xs text-slate-500">
                {empresaAtiva} — Conferência automatizada de extratos
              </p>
            </div>
          </div>

          {data && (
            <button
              onClick={exportCsv}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              <Download className="h-4 w-4" />
              Exportar CSV
            </button>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-8">
        <form
          onSubmit={handleReconcile}
          className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs"
        >
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
            <div>
              <label className="mb-2 block text-sm font-medium text-slate-700">
                1. Extrato Interno GFSIS (PDF)
              </label>
              <label className="flex cursor-pointer items-center justify-between rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-3 hover:border-emerald-500">
                <span className="truncate text-sm text-slate-600">
                  {gfsisFile ? gfsisFile.name : 'Selecionar gfsis.pdf...'}
                </span>
                <FileUp className="h-5 w-5 text-slate-400" />
                <input
                  type="file"
                  accept=".pdf"
                  className="hidden"
                  onChange={(e) => setGfsisFile(e.target.files?.[0] || null)}
                />
              </label>
            </div>

            <div>
              <label className="mb-2 block text-sm font-medium text-slate-700">
                2. Extrato Bancário Sicredi (PDF)
              </label>
              <label className="flex cursor-pointer items-center justify-between rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-3 hover:border-emerald-500">
                <span className="truncate text-sm text-slate-600">
                  {bancoFile ? bancoFile.name : 'Selecionar banco.pdf...'}
                </span>
                <FileUp className="h-5 w-5 text-slate-400" />
                <input
                  type="file"
                  accept=".pdf"
                  className="hidden"
                  onChange={(e) => setBancoFile(e.target.files?.[0] || null)}
                />
              </label>
            </div>
          </div>

          <div className="mt-5 flex flex-wrap items-center justify-between gap-4 border-t border-slate-100 pt-4">
            <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-600">
              <input
                type="checkbox"
                checked={ignoreTariffs}
                onChange={(e) => setIgnoreTariffs(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
              />
              Ocultar bloco de tarifas bancárias na visão executiva
            </label>

            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={handleReset}
                disabled={loading}
                className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                Limpar
              </button>

              <button
                type="submit"
                disabled={loading}
                className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-6 py-2.5 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                {loading ? 'Processando PDFs...' : 'Executar Conciliação'}
              </button>
            </div>
          </div>

          {error && (
            <div className="mt-4 rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">
              {error}
            </div>
          )}
        </form>

        {data && (
          <div className="mt-8 space-y-6">
            {/* Resumo executivo e divergências de origem */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-rose-200 bg-white p-5">
                <p className="text-xs font-semibold uppercase text-rose-700">
                  Só no Banco (Falta no GFSIS)
                </p>
                <p className="mt-2 text-2xl font-bold text-slate-900">{countBanco}</p>
                <p className="mt-1 text-xs text-slate-500">
                  Lançamentos no Sicredi sem correspondência no GFSIS
                </p>
              </div>

              <div className="rounded-xl border border-amber-200 bg-white p-5">
                <p className="text-xs font-semibold uppercase text-amber-700">
                  Só no GFSIS (Falta no Banco)
                </p>
                <p className="mt-2 text-2xl font-bold text-slate-900">{countGfsis}</p>
                <p className="mt-1 text-xs text-slate-500">
                  Lançamentos no GFSIS sem correspondência no Sicredi
                </p>
              </div>

              <div className="rounded-xl border border-emerald-200 bg-white p-5">
                <p className="text-xs font-semibold uppercase text-emerald-700">
                  Batendo nos Dois (Ambos)
                </p>
                <p className="mt-2 text-2xl font-bold text-slate-900">{countAmbos}</p>
                <p className="mt-1 text-xs text-slate-500">
                  Entradas/saídas conciliadas entre GFSIS e Sicredi
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-5">
                <p className="text-xs font-semibold uppercase text-slate-500">
                  Diferenças de Totais
                </p>
                <p className="mt-2 text-sm font-semibold text-slate-900">
                  Entradas: {formatBRL(data.resumo.dif_entradas)}
                </p>
                <p className="text-sm font-semibold text-slate-900">
                  Saídas: {formatBRL(data.resumo.dif_saidas)}
                </p>
                {!data.resumo.ignore_tariffs && (
                  <p className="mt-1 text-xs text-slate-500">
                    Tarifas + Capital: {formatBRL(data.resumo.dif_tarifas_capital)}
                  </p>
                )}
              </div>
            </div>

            {/* Painel principal de comparação */}
            <div className="rounded-xl border border-slate-200 bg-white">
              <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 px-6 py-4">
                <div className="flex flex-wrap gap-2">
                  <button
                    onClick={() => setActiveTab('comparacao')}
                    className={`rounded-lg px-3 py-1.5 text-sm font-medium ${activeTab === 'comparacao'
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:bg-slate-100'
                      }`}
                  >
                    Comparação Geral ({countTotal})
                  </button>

                  <button
                    onClick={() => setActiveTab('so_no_banco')}
                    className={`rounded-lg px-3 py-1.5 text-sm font-medium ${activeTab === 'so_no_banco'
                      ? 'bg-rose-100 text-rose-800'
                      : 'text-slate-600 hover:bg-slate-100'
                      }`}
                  >
                    Só no Banco ({countBanco})
                  </button>

                  <button
                    onClick={() => setActiveTab('so_no_gfsis')}
                    className={`rounded-lg px-3 py-1.5 text-sm font-medium ${activeTab === 'so_no_gfsis'
                      ? 'bg-amber-100 text-amber-800'
                      : 'text-slate-600 hover:bg-slate-100'
                      }`}
                  >
                    Só no GFSIS ({countGfsis})
                  </button>

                  <button
                    onClick={() => setActiveTab('batendo')}
                    className={`rounded-lg px-3 py-1.5 text-sm font-medium ${activeTab === 'batendo'
                      ? 'bg-emerald-100 text-emerald-800'
                      : 'text-slate-600 hover:bg-slate-100'
                      }`}
                  >
                    Batendo / Ambos ({countAmbos})
                  </button>

                  {!data.resumo.ignore_tariffs && (
                    <button
                      onClick={() => setActiveTab('tarifas')}
                      className={`rounded-lg px-3 py-1.5 text-sm font-medium ${activeTab === 'tarifas'
                        ? 'bg-slate-200 text-slate-900'
                        : 'text-slate-600 hover:bg-slate-100'
                        }`}
                    >
                      Tarifas ({data.tarifas.gfsis.length})
                    </button>
                  )}
                </div>

                {/* Filtros */}
                <div className="flex flex-wrap items-center gap-2">
                  {activeTab === 'comparacao' && (
                    <>
                      <select
                        value={originFilter}
                        onChange={(e) => setOriginFilter(e.target.value as OriginFilter)}
                        className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-700"
                      >
                        <option value="TODOS">Origem: Todos</option>
                        <option value="BANCO">Origem: Só no Banco</option>
                        <option value="GFSIS">Origem: Só no GFSIS</option>
                        <option value="AMBOS">Origem: Ambos (Batendo)</option>
                      </select>

                      <select
                        value={statusFilter}
                        onChange={(e) => setStatusFilter(e.target.value)}
                        className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-700"
                      >
                        <option value="TODOS">Status: Todos</option>
                        {statusOptions.map((st) => (
                          <option key={st} value={st}>
                            {st}
                          </option>
                        ))}
                      </select>
                    </>
                  )}

                  <select
                    value={flowFilter}
                    onChange={(e) =>
                      setFlowFilter(e.target.value as 'TODOS' | 'ENTRADAS' | 'SAIDAS')
                    }
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-700"
                  >
                    <option value="TODOS">Entradas e Saídas</option>
                    <option value="ENTRADAS">Somente Entradas (+)</option>
                    <option value="SAIDAS">Somente Saídas (-)</option>
                  </select>

                  <div className="relative">
                    <Search className="absolute top-2.5 left-3 h-4 w-4 text-slate-400" />
                    <input
                      type="text"
                      placeholder="Buscar cliente, data ou status..."
                      value={searchTerm}
                      onChange={(e) => setSearchTerm(e.target.value)}
                      className="rounded-lg border border-slate-300 py-1.5 pr-3 pl-9 text-sm"
                    />
                  </div>
                </div>
              </div>

              <div className="px-6 py-2.5 text-xs text-slate-500 border-b border-slate-100 bg-slate-50/60">
                Exibindo <strong>{filteredRows.length}</strong> registro(s)
              </div>

              <div className="overflow-x-auto">
                {activeTab !== 'tarifas' ? (
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                      <tr>
                        <th className="px-4 py-3">Origem / Diagnóstico</th>
                        <th className="px-4 py-3">Status (CSV)</th>
                        <th className="px-4 py-3">GFSIS (Data / Descrição)</th>
                        <th className="px-4 py-3">Sicredi (Data / Descrição)</th>
                        <th className="px-4 py-3 text-right">Valor</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {filteredRows.map((row) => {
                        const badgeClass =
                          row.origem === 'BANCO'
                            ? 'bg-rose-100 text-rose-800'
                            : row.origem === 'GFSIS'
                              ? 'bg-amber-100 text-amber-800'
                              : 'bg-emerald-100 text-emerald-800';

                        return (
                          <tr key={row.id} className="hover:bg-slate-50 align-top">
                            <td className="px-4 py-3 whitespace-nowrap">
                              <span
                                className={`inline-block rounded px-2 py-0.5 text-xs font-semibold ${badgeClass}`}
                              >
                                {row.diagnostico}
                              </span>
                            </td>
                            <td className="px-4 py-3 whitespace-nowrap text-xs font-medium text-slate-600">
                              {row.statusCsv}
                            </td>
                            <td className="px-4 py-3 text-slate-700">
                              {row.origem === 'BANCO' ? (
                                <span className="italic text-rose-700">
                                  Não consta no GFSIS
                                </span>
                              ) : (
                                <div>
                                  <span className="mr-2 font-semibold text-slate-900">
                                    {row.dataGfsis}
                                  </span>
                                  <span>{row.descGfsis}</span>
                                </div>
                              )}
                            </td>
                            <td className="px-4 py-3 text-slate-700">
                              {row.origem === 'GFSIS' ? (
                                <span className="italic text-amber-700">
                                  Não consta no Banco
                                </span>
                              ) : (
                                <div>
                                  <span className="mr-2 font-semibold text-slate-900">
                                    {row.dataBanco}
                                  </span>
                                  <span>{row.descBanco}</span>
                                </div>
                              )}
                            </td>
                            <td
                              className={`whitespace-nowrap px-4 py-3 text-right font-semibold ${row.valor < 0 ? 'text-rose-600' : 'text-emerald-600'
                                }`}
                            >
                              {formatBRL(row.valor)}
                            </td>
                          </tr>
                        );
                      })}
                      {filteredRows.length === 0 && (
                        <tr>
                          <td colSpan={5} className="px-6 py-8 text-center text-slate-500">
                            Nenhum lançamento encontrado para os filtros selecionados.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                ) : (
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                      <tr>
                        <th className="px-6 py-3">Data</th>
                        <th className="px-6 py-3">Descrição Consolidada no GFSIS</th>
                        <th className="px-6 py-3 text-right">Valor</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {data.tarifas.gfsis.map((t) => (
                        <tr key={t.id} className="hover:bg-slate-50">
                          <td className="whitespace-nowrap px-6 py-3 font-medium">{t.date}</td>
                          <td className="px-6 py-3 text-slate-700">{t.desc}</td>
                          <td className="whitespace-nowrap px-6 py-3 text-right font-semibold text-rose-600">
                            {formatBRL(t.val)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}