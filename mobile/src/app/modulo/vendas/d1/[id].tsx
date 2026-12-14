import { useQueryClient } from '@tanstack/react-query';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { AvisoErro, Folha } from '@/components/chamados/folha';
import { EsqueletoBloco, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { COR_D1, FormularioVerificacao, ResumoVerificacao, ROTULO_D1 } from '@/components/modulos/vendas/d1';
import { irParaVenda, Secao } from '@/components/modulos/vendas/pecas';
import { Botao, Campo, Cartao, EstadoErro, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoD1, useOpcoesD1, useVendaD1 } from '@/hooks/modulos/vendas_gestao';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { VendaD1 } from '@/services/modulos/vendas_gestao';
import { reais } from '@/utils/dinheiro';

/** Uma venda na Auditoria D-1: tudo o que foi lançado, os pontos de atenção e a decisão. */
export default function ConferirVendaD1() {
  const { id: param } = useLocalSearchParams<{ id: string }>();
  const id = Number(param);
  const cliente = useQueryClient();
  const cores = useCores();
  const q = useVendaD1(id);
  const opcoes = useOpcoesD1();
  const acao = useAcaoD1(id);
  const [reabrindo, setReabrindo] = useState(false);
  const [motivo, setMotivo] = useState('');
  const [resposta, setResposta] = useState('');
  const v = q.data;
  const ver = v?.verificacao;
  const aberta = ver?.contestacoes.find((c) => c.status === 'ABERTA');
  const pendente = v?.status === 'PENDENTE' || !ver;

  /** A próxima pendente do mesmo dia, como o "Salvar e próxima" da web. */
  function proxima() {
    const lista = cliente.getQueryData<VendaD1[]>(['m', 'vendas', 'd1', 'lista', 'dia', v?.dia ?? '']);
    return lista?.find((x) => x.status === 'PENDENTE' && x.id !== id)?.id;
  }

  function decidir(procedente: boolean) {
    if (!aberta) return;
    const enviar = () =>
      acao.mutate({ acao: 'decidir', contestacao: aberta.id, procedente, resposta: resposta.trim() }, { onSuccess: () => Alert.alert('Pronto', procedente ? 'Contestação procedente: venda desfeita.' : 'Contestação improcedente: correção mantida.') });
    if (!procedente) return enviar();
    Alert.alert('Contestação procedente?', 'As correções do D-1 serão desfeitas e a venda volta ao que era.', [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Confirmar', onPress: enviar },
    ]);
  }

  return (
    <TelaModulo titulo={`Venda #${param}`} subtitulo={v ? [v.data, v.pdv].filter(Boolean).join(' · ') : undefined} carregando={q.isPending} erro={q.isError && !v ? q.error : undefined} aoAtualizar={() => void q.refetch()} atualizando={q.isRefetching}>
      {v ? (
        <>
          <Cartao style={{ padding: 16, gap: 8 }}>
            <View className="flex-row items-center gap-2">
              <Texto variante="titulo2" className="flex-1">
                {reais(v.receita)}
              </Texto>
              <Selo texto={ROTULO_D1[v.status] ?? v.status} cor={COR_D1[v.status] ?? cores.texto3} />
            </View>
            <View>
              <LinhaValor rotulo="Cliente" valor={v.cliente || 'Sem cliente'} />
              <LinhaValor rotulo="CPF / CNPJ" valor={v.cpf || '—'} />
              <LinhaValor rotulo="Telefone" valor={v.telefone || '—'} />
              <LinhaValor rotulo="Vendedor" valor={v.vendedor || '—'} />
              <LinhaValor rotulo="Lançada" valor={[v.lancada_em, v.lancada_por].filter(Boolean).join(' · ') || '—'} />
              <LinhaValor rotulo="Tipo" valor={[v.tipo_venda, v.comprovante].filter(Boolean).join(' · ') || '—'} />
            </View>
            {v.observacao ? <Texto variante="legenda" tom="suave">{`Obs.: ${v.observacao}`}</Texto> : null}
            <Botao titulo="Abrir a venda" variante="secundario" tamanho="sm" icone="receipt-outline" onPress={() => irParaVenda(id)} />
          </Cartao>

          {v.servicos.length ? (
            <Secao titulo={`Serviços (${v.servicos.length})`} icone="cellular-outline">
              {v.servicos.map((s) => (
                <Item
                  key={s.ref}
                  nome={[s.tipo, s.nome].filter(Boolean).join(' · ')}
                  valor={`${reais(s.valor)}/mês`}
                  excluido={s.excluido}
                  linhas={[
                    s.acesso && `Linha ${s.acesso}`,
                    s.plano_anterior && `Antes: ${s.plano_anterior}${s.valor_anterior != null ? ` (${reais(s.valor_anterior)})` : ''}`,
                    s.delta != null && `Delta ${reais(s.delta)}`,
                    s.ordem && `Ordem ${s.ordem}`,
                    s.instalacao && `Instalação ${s.instalacao}`,
                    s.portabilidade && 'Portabilidade',
                  ]}
                />
              ))}
            </Secao>
          ) : null}
          {v.produtos.length ? (
            <Secao titulo={`Produtos (${v.produtos.length})`} icone="phone-portrait-outline">
              {v.produtos.map((p) => (
                <Item
                  key={p.ref}
                  nome={p.nome}
                  valor={reais(p.total)}
                  excluido={p.excluido}
                  linhas={[
                    p.qtde > 1 && `${p.qtde} un. de ${reais(p.valor)}`,
                    p.serial ? `Serial ${p.serial}` : 'Sem serial',
                    p.sku && `SKU ${p.sku}`,
                    p.sugerido != null && p.sugerido !== p.valor && `Tabela ${reais(p.sugerido)}`,
                    p.editado && 'Valor editado à mão',
                  ]}
                />
              ))}
            </Secao>
          ) : null}
          {v.pagamentos.length ? (
            <Secao titulo="Pagamento" icone="card-outline">
              {v.pagamentos.map((p, i) => (
                <LinhaValor key={i} rotulo={[p.forma, p.parcelas ? `${p.parcelas}x` : '', p.nsu ? `NSU ${p.nsu}` : ''].filter(Boolean).join(' · ')} valor={reais(p.valor)} />
              ))}
            </Secao>
          ) : null}

          {pendente ? (
            opcoes.data ? (
              <FormularioVerificacao
                key={id}
                v={v}
                opcoes={opcoes.data}
                gravando={acao.isPending}
                erro={acao.isError ? mensagemDoErro(acao.error) : null}
                aoSalvar={(f) =>
                  acao.mutate(
                    { acao: 'verificar', ...f },
                    {
                      onSuccess: () => {
                        const outra = proxima();
                        const msg = f.status === 'CONFORME' ? 'Venda conforme.' : 'Venda corrigida. O vendedor foi avisado.';
                        Alert.alert('Conferência salva', msg, [
                          { text: 'Voltar à lista', style: 'cancel', onPress: () => router.back() },
                          ...(outra ? [{ text: 'Próxima pendente', onPress: () => router.replace({ pathname: '/modulo/vendas/d1/[id]', params: { id: String(outra) } } as unknown as Href) }] : []),
                        ]);
                      },
                    },
                  )
                }
              />
            ) : opcoes.isError ? (
              <EstadoErro mensagem={mensagemDoErro(opcoes.error)} aoTentar={() => void opcoes.refetch()} />
            ) : (
              <EsqueletoBloco linhas={3} />
            )
          ) : ver ? (
            <Cartao style={{ padding: 16, gap: 14 }}>
              <Texto variante="titulo3">Conferência</Texto>
              <ResumoVerificacao ver={ver} />
              {aberta ? (
                <>
                  <Campo rotulo="Resposta ao vendedor" ajuda="Obrigatória quando a contestação é improcedente." value={resposta} onChangeText={setResposta} multiline />
                  <AvisoErro mensagem={acao.isError ? mensagemDoErro(acao.error) : null} />
                  <Botao titulo="Procedente: desfazer a correção" carregando={acao.isPending} onPress={() => decidir(true)} />
                  <Botao titulo="Improcedente: manter" variante="secundario" desativado={acao.isPending || resposta.trim().length < 5} onPress={() => decidir(false)} />
                </>
              ) : (
                <Botao titulo="Reabrir conferência" variante="secundario" icone="refresh" onPress={() => setReabrindo(true)} />
              )}
            </Cartao>
          ) : null}

          {v.rastro.length ? (
            <Secao titulo="Rastro da venda" icone="git-branch-outline">
              {v.rastro.map((r, i) => (
                <View key={i} className="gap-0.5 py-2">
                  <Texto variante="legenda">{r.txt}</Texto>
                  <Texto variante="legenda" tom="fraco">
                    {[r.quando, r.quem, r.motivo].filter(Boolean).join(' · ')}
                  </Texto>
                </View>
              ))}
            </Secao>
          ) : null}

          <Folha
            aberta={reabrindo}
            aoFechar={() => setReabrindo(false)}
            titulo="Reabrir conferência"
            subtitulo="Desfaz as correções e volta a venda para pendente."
            acao={{
              titulo: 'Reabrir',
              carregando: acao.isPending,
              onPress: () =>
                acao.mutate(
                  { acao: 'reabrir', motivo: motivo.trim() },
                  {
                    onSuccess: () => {
                      setReabrindo(false);
                      setMotivo('');
                    },
                  },
                ),
            }}>
            <Campo rotulo="Motivo (opcional)" value={motivo} onChangeText={setMotivo} multiline />
            <AvisoErro mensagem={reabrindo && acao.isError ? mensagemDoErro(acao.error) : null} />
          </Folha>
        </>
      ) : null}
    </TelaModulo>
  );
}

function Item({ nome, valor, excluido, linhas }: { nome: string; valor: string; excluido: boolean; linhas: (string | false | null | undefined)[] }) {
  return (
    <View className="gap-1 py-2" style={{ opacity: excluido ? 0.55 : 1 }}>
      <View className="flex-row items-start gap-3">
        <Texto variante="corpoForte" className="flex-1" style={excluido ? { textDecorationLine: 'line-through' } : undefined}>
          {nome}
        </Texto>
        <Texto variante="corpoForte">{valor}</Texto>
      </View>
      <Texto variante="legenda" tom="suave" selectable>
        {linhas.filter(Boolean).join(' · ')}
      </Texto>
      {excluido ? <Selo texto="Tirado pelo D-1" cor={estado.perigo} /> : null}
    </View>
  );
}
