import { useMemo, useState } from 'react';
import { Platform, View } from 'react-native';

import { CampoData, compartilharCsv, dataBr, FiltroLista, Pilulas, Resultado } from '@/components/modulos/checklists/gestao';
import { BarraProgresso, COR_CHECKLIST } from '@/components/modulos/checklists/pecas';
import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { Avatar, Botao, Cartao, Entrada, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useRelatorio } from '@/hooks/modulos/checklists';
import { mensagemDoErro } from '@/services/api';
import { checklists, type FiltrosExecucoes } from '@/services/modulos/checklists';

const STATUS = [
  { valor: '', rotulo: 'Todos' },
  { valor: 'completed', rotulo: 'Concluídos' },
  { valor: 'pending', rotulo: 'Pendentes' },
  { valor: 'overdue', rotulo: 'Atrasados' },
];

/** Relatório de quem fez e quem não fez (checklist_reports da web) e a exportação em CSV (export_checklists). */
export default function RelatorioChecklists() {
  const [de, setDe] = useState('');
  const [ate, setAte] = useState('');
  const [modelo, setModelo] = useState<number | null>(null);
  const [setor, setSetor] = useState<number | null>(null);
  const [status, setStatus] = useState('');
  const filtros: FiltrosExecucoes = useMemo(() => ({ de, ate, modelo, setor, status }), [de, ate, modelo, setor, status]);
  const { data, isPending, isError, error, refetch, isRefetching } = useRelatorio(filtros);
  const [exportando, setExportando] = useState(false);
  const [falhaExportar, setFalhaExportar] = useState<string | null>(null);

  async function exportar() {
    setExportando(true);
    setFalhaExportar(null);
    try {
      const csv = await checklists.exportar(filtros);
      await compartilharCsv(csv, `checklists_${de || 'ultimos-30-dias'}_${ate || 'hoje'}.csv`);
    } catch (e) {
      setFalhaExportar(mensagemDoErro(e));
    } finally {
      setExportando(false);
    }
  }

  const t = data?.totais;
  return (
    <TelaModulo
      titulo="Relatório"
      subtitulo={data ? `${dataBr(data.de)} a ${dataBr(data.ate)}` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {data && t ? (
        <>
          <View className="flex-row gap-3">
            <View className="flex-1">
              <CampoData rotulo="De" iso={de} aoMudar={setDe} />
            </View>
            <View className="flex-1">
              <CampoData rotulo="Até" iso={ate} aoMudar={setAte} />
            </View>
          </View>
          <View className="flex-row gap-3">
            <View className="flex-1">
              <FiltroLista rotulo="Checklist" itens={data.modelos} valor={modelo} aoEscolher={setModelo} />
            </View>
            <View className="flex-1">
              <FiltroLista rotulo="Setor" itens={data.setores} valor={setor} aoEscolher={setSetor} />
            </View>
          </View>
          <Pilulas opcoes={STATUS} valor={status} aoEscolher={setStatus} />
          {Platform.OS !== 'web' ? (
            <Botao titulo={exportando ? 'Gerando o arquivo…' : 'Exportar CSV'} icone="share-outline" variante="secundario" carregando={exportando} onPress={() => void exportar()} />
          ) : null}
          <Texto variante="legenda" tom="fraco">
            O CSV é o mesmo do portal (uma linha por tarefa). Sem datas, a exportação pega os últimos 30 dias; a tela, os últimos 7.
          </Texto>
          {falhaExportar ? <Resultado texto={falhaExportar} erro /> : null}

          <View className="flex-row flex-wrap gap-3">
            <Indicador icone="list-outline" rotulo="Total" valor={String(t.total)} />
            <Indicador icone="checkmark-done-outline" rotulo="Concluídos" valor={String(t.feitos)} detalhe={`${t.taxa}%`} cor={estado.sucesso} />
            <Indicador icone="time-outline" rotulo="Pendentes" valor={String(t.pendentes)} cor={estado.alerta} />
            <Indicador icone="alert-circle-outline" rotulo="Atrasados" valor={String(t.atrasados)} cor={estado.perigo} />
          </View>

          {!data.pessoas.length ? <Texto tom="suave" className="text-center">Ninguém no período.</Texto> : null}
          {data.pessoas.map((p, i) => (
            <Entrada key={p.pessoa.id} indice={i < 8 ? i : 0}>
              <Cartao style={{ padding: 14, gap: 10 }}>
                <View className="flex-row items-center gap-3">
                  <Avatar nome={p.pessoa.nome} foto={p.pessoa.foto} tamanho={34} />
                  <View className="flex-1">
                    <Texto variante="corpoForte" numberOfLines={1}>
                      {p.pessoa.nome}
                    </Texto>
                    {p.pessoa.setor ? (
                      <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                        {p.pessoa.setor}
                      </Texto>
                    ) : null}
                  </View>
                  <Texto variante="corpoForte" style={{ color: p.taxa >= 80 ? estado.sucesso : p.taxa >= 50 ? estado.alerta : estado.perigo }}>{`${p.taxa}%`}</Texto>
                </View>
                <BarraProgresso valor={p.taxa} cor={COR_CHECKLIST} />
                <Texto variante="legenda" tom="suave">
                  {`${p.feitos} de ${p.total} concluídos · ${p.pendentes} pendentes · ${p.aguardando} aguardando · ${p.atrasados} atrasados`}
                </Texto>
              </Cartao>
            </Entrada>
          ))}
        </>
      ) : null}
    </TelaModulo>
  );
}
