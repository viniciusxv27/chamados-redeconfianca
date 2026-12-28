import { useState } from 'react';
import { View } from 'react-native';

import { LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { avisarResultado, Aviso, CampoValor, confirmar, dataBR, Folha, textoDoNumero } from '@/components/modulos/financeiro/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoFinanceiro, useFechamento } from '@/hooks/modulos/financeiro';
import { type CorpoForm, financeiro, type LinhaFechamento } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const ESTADO: Record<string, { texto: string; cor: string }> = {
  aberto: { texto: 'Aberto', cor: estado.sucesso },
  vencido: { texto: 'Prazo vencido', cor: estado.perigo },
  bloqueado: { texto: 'Bloqueado', cor: '#6B7280' },
  futuro: { texto: 'Ainda não chegou', cor: '#9CA3AF' },
};

/** Fechamento de caixa (/financeiro/fechamento/): o dia de cada loja, aberto até a hora limite do dia seguinte. */
export default function FechamentoCaixa() {
  const [dia, setDia] = useState<string | undefined>(undefined);
  const { data, isPending, error, refetch, isRefetching } = useFechamento(dia);
  const [editando, setEditando] = useState<LinhaFechamento | null>(null);
  const bloquear = useAcaoFinanceiro((corpo: CorpoForm) => financeiro.bloquearFechamento(corpo));

  return (
    <TelaModulo
      titulo="Fechamento de caixa"
      subtitulo={data ? `${dataBR(data.data)} · ${data.preenchidos}/${data.linhas.length} preenchidos` : undefined}
      carregando={isPending}
      erro={error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={
        data?.e_superadmin ? (
          <BotaoIcone icone="key-outline" rotulo="Prazo e acessos (portal)" onPress={() => void abrirNoPortal('/financeiro/fechamento/acessos/', 'Fechamento: acessos')} />
        ) : undefined
      }>
      {data ? (
        <>
          <View className="flex-row items-center justify-between">
            <BotaoIcone icone="chevron-back" rotulo="Dia anterior" onPress={() => setDia(data.anterior)} />
            <Texto variante="titulo3">{dataBR(data.data)}</Texto>
            {data.seguinte ? <BotaoIcone icone="chevron-forward" rotulo="Próximo dia" onPress={() => setDia(data.seguinte!)} /> : <View style={{ width: 40 }} />}
          </View>
          <Aviso
            texto={`Aberto até ${dataHora(data.prazo)}.${data.travar_apos_prazo ? ' Depois disso, só o SUPERADMIN altera.' : ''}${data.papel === 'VISUALIZADOR' ? ' Seu acesso é só de leitura.' : ''}`}
            cor={data.estado_dia === 'aberto' ? estado.info : estado.alerta}
          />
          <View className="gap-3">
            {data.linhas.map((l) => {
              const e = ESTADO[l.estado] ?? ESTADO.aberto!;
              const f = l.fechamento;
              return (
                <Cartao key={l.loja.id} style={{ padding: 14, gap: 8 }}>
                  <View className="flex-row items-center justify-between gap-2">
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {l.loja.nome}
                    </Texto>
                    <Selo texto={f?.bloqueado ? 'Bloqueado' : f ? e.texto : 'Não preenchido'} cor={f?.bloqueado ? '#6B7280' : f ? e.cor : estado.alerta} />
                  </View>
                  {f ? (
                    <View>
                      <LinhaValor rotulo="Entradas · sangrias" valor={`${reais(f.entradas)} · ${reais(f.sangrias)}`} />
                      <LinhaValor rotulo="Caixa físico" valor={f.caixa_fisico != null ? reais(f.caixa_fisico) : '—'} />
                      <LinhaValor rotulo="AgoraCred" valor={reais(f.agoracred)} />
                      <LinhaValor rotulo="Renova Allied · Vini" valor={`${f.renova_allied_qtd} · ${f.renova_vini_qtd} (${reais(f.renova_vini_valor)})`} />
                      {f.observacao ? <Texto variante="legenda" tom="suave">{f.observacao}</Texto> : null}
                      <Texto variante="legenda" tom="fraco">{`por ${f.atualizado_por ?? '—'} em ${dataHora(f.atualizado_em)}`}</Texto>
                    </View>
                  ) : (
                    <Texto variante="legenda" tom="fraco">
                      {`Sistema: entradas ${reais(l.sugestao.entradas ?? 0)} · sangrias ${reais(l.sugestao.sangrias ?? 0)}`}
                    </Texto>
                  )}
                  {l.movimento ? (
                    <View>
                      <LinhaValor rotulo="Saldo em caixa" valor={l.movimento.saldo != null ? reais(l.movimento.saldo) : '—'} />
                      <LinhaValor rotulo="Depósitos do dia" valor={reais(l.movimento.depositos)} />
                      {l.movimento.sangrias.map((s) => (
                        <LinhaValor key={s.id} rotulo={`${s.categoria} · ${s.descricao}`} valor={reais(s.valor)} />
                      ))}
                    </View>
                  ) : null}
                  <View className="flex-row flex-wrap gap-2">
                    {l.pode_alterar ? <Botao titulo={f ? 'Editar' : 'Preencher'} icone="create-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setEditando(l)} /> : null}
                    {data.pode_editar && l.estado !== 'futuro' ? (
                      <Botao
                        titulo={f?.bloqueado ? 'Desbloquear' : 'Bloquear'}
                        icone={f?.bloqueado ? 'lock-open-outline' : 'lock-closed-outline'}
                        variante="secundario"
                        tamanho="sm"
                        larguraTotal={false}
                        carregando={bloquear.isPending}
                        onPress={async () => {
                          const acao = f?.bloqueado ? 'desbloquear' : 'bloquear';
                          if (await confirmar(`${f?.bloqueado ? 'Desbloquear' : 'Bloquear'} o dia?`, `${l.loja.nome} · ${dataBR(data.data)}`))
                            void avisarResultado(bloquear.mutateAsync({ data: data.data, loja: l.loja.id, acao }));
                        }}
                      />
                    ) : null}
                  </View>
                </Cartao>
              );
            })}
          </View>
          {data.historico?.length ? (
            <Cartao style={{ padding: 14, gap: 6 }}>
              <Texto variante="rotulo" tom="fraco">
                Últimos dias
              </Texto>
              {data.historico.map((h) => (
                <LinhaValor key={h.data} rotulo={dataBR(h.data)} valor={`${reais(h.entradas)}${h.bloqueado ? ' · bloqueado' : ''}`} />
              ))}
            </Cartao>
          ) : null}
          <FolhaFechamento dia={data.data} linha={editando} aoFechar={() => setEditando(null)} />
        </>
      ) : null}
    </TelaModulo>
  );
}

function FolhaFechamento({ dia, linha, aoFechar }: { dia: string; linha: LinhaFechamento | null; aoFechar: () => void }) {
  return (
    <Folha aberta={!!linha} titulo={linha ? `${linha.loja.nome} · ${dataBR(dia)}` : ''} aoFechar={aoFechar}>
      {linha ? <CorpoFechamento key={`${linha.loja.id}-${dia}`} dia={dia} linha={linha} aoFechar={aoFechar} /> : null}
    </Folha>
  );
}

function CorpoFechamento({ dia, linha, aoFechar }: { dia: string; linha: LinhaFechamento; aoFechar: () => void }) {
  const salvar = useAcaoFinanceiro((corpo: CorpoForm) => financeiro.salvarFechamento(corpo));
  const [v, setV] = useState<Record<string, string>>(() => {
    const f = linha.fechamento;
    const s = linha.sugestao;
    // Sem fechamento ainda: começa com o que a Contagem de Caixa, as sangrias e as vendas já registraram.
    return {
      entradas: textoDoNumero(f?.entradas ?? s.entradas ?? null),
      sangrias: textoDoNumero(f?.sangrias ?? s.sangrias ?? null),
      caixa_fisico: textoDoNumero(f ? f.caixa_fisico : (s.caixa_fisico ?? null)),
      agoracred: textoDoNumero(f?.agoracred ?? s.agoracred ?? null),
      renova_allied_qtd: String(f?.renova_allied_qtd ?? s.renova_allied_qtd ?? 0),
      renova_vini_valor: textoDoNumero(f?.renova_vini_valor ?? s.renova_vini_valor ?? null),
      renova_vini_qtd: String(f?.renova_vini_qtd ?? s.renova_vini_qtd ?? 0),
      observacao: f?.observacao ?? '',
    };
  });
  const registradas = linha.movimento?.sangrias_registradas ?? null;
  const muda = (k: string) => (x: string) => setV((o) => ({ ...o, [k]: x }));
  return (
    <>
      <CampoValor rotulo="Entradas" valor={v.entradas ?? ''} aoMudar={muda('entradas')} />
      {registradas != null ? (
        <LinhaValor rotulo="Sangrias (da área de Sangrias)" valor={reais(registradas)} />
      ) : (
        <CampoValor rotulo="Sangrias" valor={v.sangrias ?? ''} aoMudar={muda('sangrias')} />
      )}
      <CampoValor rotulo="Contagem do caixa físico" valor={v.caixa_fisico ?? ''} aoMudar={muda('caixa_fisico')} ajuda="Deixe vazio se não contou." />
      <CampoValor rotulo="AgoraCred" valor={v.agoracred ?? ''} aoMudar={muda('agoracred')} />
      <Campo rotulo="Renova Allied (quantidade)" keyboardType="number-pad" value={v.renova_allied_qtd ?? ''} onChangeText={(x) => muda('renova_allied_qtd')(x.replace(/\D/g, ''))} />
      <CampoValor rotulo="Renova Vini (valor)" valor={v.renova_vini_valor ?? ''} aoMudar={muda('renova_vini_valor')} />
      <Campo rotulo="Renova Vini (quantidade)" keyboardType="number-pad" value={v.renova_vini_qtd ?? ''} onChangeText={(x) => muda('renova_vini_qtd')(x.replace(/\D/g, ''))} />
      <Campo rotulo="Observação" value={v.observacao ?? ''} onChangeText={muda('observacao')} multiline />
      <Botao
        titulo="Salvar fechamento"
        icone="checkmark"
        carregando={salvar.isPending}
        onPress={() => void avisarResultado(salvar.mutateAsync({ ...v, data: dia, loja: linha.loja.id }), aoFechar)}
      />
    </>
  );
}
