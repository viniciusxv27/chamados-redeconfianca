import * as Clipboard from 'expo-clipboard';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { abrirArquivo, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { avisarResultado, CartaoTitulo, confirmar, COR_PAGAR, COR_RECEBER, dataBR, FolhaTexto, Secao, SeloSituacao } from '@/components/modulos/financeiro/pecas';
import { Botao, BotaoIcone, Cartao, Icone, Selo, Texto } from '@/components/ui';
import { useAcaoFinanceiro, useTitulo } from '@/hooks/modulos/financeiro';
import { useCores } from '@/providers/tema';
import { type BaixaItem, financeiro } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/** A tela do título (financeiro/titulo.html): dados, pagamentos, parcelas, histórico e as ações liberadas. */
export default function DetalheTitulo() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const { data: t, isPending, error, refetch, isRefetching } = useTitulo(numero);
  const cores = useCores();
  const [folha, setFolha] = useState<'cancelar' | { estornar: BaixaItem } | null>(null);
  const cancelar = useAcaoFinanceiro((motivo: string) => financeiro.cancelar(numero, motivo));
  const excluir = useAcaoFinanceiro(() => financeiro.excluir(numero));
  const estornar = useAcaoFinanceiro(({ baixa, motivo }: { baixa: number; motivo: string }) => financeiro.estornarBaixa(baixa, motivo));
  const pagar = t?.tipo === 'PAGAR';
  const cor = pagar ? COR_PAGAR : COR_RECEBER;

  return (
    <TelaModulo
      titulo={t ? t.descricao : 'Título'}
      subtitulo={t ? `${pagar ? 'A pagar' : 'A receber'} · vence ${dataBR(t.vencimento)}${t.rotulo_parcela ? ` · ${t.rotulo_parcela}` : ''}` : undefined}
      carregando={isPending}
      erro={error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      esqueleto="detalhe"
      direita={t ? <BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal(t.caminho_web, 'Título')} /> : undefined}>
      {t ? (
        <>
          <Cartao style={{ padding: 16, gap: 10 }}>
            <View className="flex-row items-center justify-between">
              <View className="gap-1">
                <Texto variante="rotulo" tom="fraco">
                  Valor
                </Texto>
                <Texto variante="titulo2" style={{ color: cor }}>
                  {reais(t.valor)}
                </Texto>
              </View>
              <SeloSituacao status={t.status} nome={t.status_nome} />
            </View>
            {t.status !== 'CANCELADO' ? (
              <View className="flex-row justify-between">
                <Texto variante="legenda" tom="suave">{`${pagar ? 'Pago' : 'Recebido'} ${reais(t.valor_baixado)}`}</Texto>
                <Texto variante="legenda" tom="suave">{`Saldo ${reais(t.saldo)}`}</Texto>
              </View>
            ) : null}
          </Cartao>

          <View className="gap-3">
            {t.pode.baixar ? <Botao titulo={pagar ? 'Pagar' : 'Receber'} icone="checkmark" onPress={() => router.push(`/modulo/financeiro/baixar?titulo=${t.id}` as Href)} /> : null}
            <View className="flex-row flex-wrap gap-2">
              {t.pode.editar ? (
                <Botao titulo="Editar" icone="create-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => router.push(`/modulo/financeiro/novo?id=${t.id}` as Href)} />
              ) : null}
              {t.pode.ratear ? (
                <Botao
                  titulo={t.rateios.length ? 'Editar rateio' : 'Ratear entre lojas'}
                  icone="pie-chart-outline"
                  variante="secundario"
                  tamanho="sm"
                  larguraTotal={false}
                  onPress={() => router.push(`/modulo/financeiro/ratear?id=${t.id}` as Href)}
                />
              ) : null}
              {t.pode.cancelar ? <Botao titulo="Cancelar" icone="ban-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setFolha('cancelar')} /> : null}
              {t.pode.excluir ? (
                <Botao
                  titulo="Excluir"
                  icone="trash-outline"
                  variante="perigo"
                  tamanho="sm"
                  larguraTotal={false}
                  carregando={excluir.isPending}
                  onPress={async () => {
                    if (await confirmar('Excluir o título?', 'Só some o que nunca teve baixa. Fica registrado na rastreabilidade.', 'Excluir', true))
                      void avisarResultado(excluir.mutateAsync(undefined), () => router.back());
                  }}
                />
              ) : null}
            </View>
          </View>

          <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
            <LinhaValor rotulo={pagar ? 'Fornecedor' : 'Cliente'} valor={[t.pessoa_nome, t.pessoa_documento].filter(Boolean).join(' · ') || '—'} />
            <LinhaValor rotulo="Loja" valor={t.loja?.nome ?? '—'} />
            {t.numero ? <LinhaValor rotulo="Nº do lançamento" valor={`Nº ${t.numero}`} /> : null}
            <LinhaValor rotulo="Nº do documento" valor={t.numero_documento ?? '—'} />
            <LinhaValor rotulo="Emissão · competência" valor={`${dataBR(t.emissao)}${t.competencia ? ` · ${t.competencia.slice(5)}/${t.competencia.slice(0, 4)}` : ''}`} />
            <LinhaValor rotulo="Plano de contas" valor={t.plano ? `${t.plano.codigo} ${t.plano.nome}` : '—'} />
            <LinhaValor rotulo="Conta e forma previstas" valor={[t.conta_prevista?.nome, t.forma_nome].filter(Boolean).join(' · ') || '—'} />
            <LinhaValor rotulo="Origem" valor={`${t.origem_nome}${t.nota ? ` · NF ${t.nota.numero}` : ''}`} />
          </Cartao>

          {t.rateios.length ? (
            <Secao titulo="Rateio entre lojas">
              <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
                {t.rateios.map((r) => (
                  <LinhaValor key={`${r.loja.id ?? 'o'}-${r.loja.nome}`} rotulo={r.loja.id == null ? `${r.loja.nome} (digitada)` : r.loja.nome} valor={reais(r.valor)} />
                ))}
              </Cartao>
            </Secao>
          ) : null}

          {t.codigo_barras || t.pix_favorecido || t.observacao || t.anexo || t.cancelado || t.nota_fiscal_id ? (
            <Cartao style={{ padding: 16, gap: 12 }}>
              {t.codigo_barras ? (
                <CopiarLinha rotulo="Linha digitável" valor={t.codigo_barras} />
              ) : null}
              {t.pix_favorecido ? <CopiarLinha rotulo="PIX do favorecido" valor={t.pix_favorecido} /> : null}
              {t.observacao ? (
                <View className="gap-1">
                  <Texto variante="rotulo" tom="fraco">
                    Observação
                  </Texto>
                  <Texto variante="corpo">{t.observacao}</Texto>
                </View>
              ) : null}
              {t.anexo ? (
                <Botao titulo={t.anexo_nome ?? 'Abrir anexo'} icone="attach" variante="secundario" tamanho="sm" onPress={() => void abrirArquivo(t.anexo!, t.anexo_nome ?? undefined)} />
              ) : null}
              {t.nota_fiscal_id ? (
                <Botao titulo="Ver a nota fiscal" icone="document-text-outline" variante="secundario" tamanho="sm" onPress={() => router.push(`/modulo/financeiro/nota/${t.nota_fiscal_id}` as Href)} />
              ) : null}
              {t.cancelado ? (
                <Texto variante="legenda" tom="suave">{`Cancelado por ${t.cancelado.por ?? '—'} em ${dataHora(t.cancelado.em)} — ${t.cancelado.motivo}`}</Texto>
              ) : null}
            </Cartao>
          ) : null}

          <Secao titulo={pagar ? 'Pagamentos' : 'Recebimentos'}>
            {t.baixas.length ? (
              <View className="gap-3">
                {t.baixas.map((b) => (
                  <Cartao key={b.id} style={{ padding: 14, gap: 6, opacity: b.estornada ? 0.7 : 1 }}>
                    <View className="flex-row items-start justify-between gap-3">
                      <View className="flex-1 gap-0.5">
                        <Texto variante="corpoForte" style={b.estornada ? { textDecorationLine: 'line-through' } : undefined}>
                          {`${dataBR(b.data)} · ${b.conta?.nome ?? '—'} · ${b.forma_nome}`}
                        </Texto>
                        <Texto variante="legenda" tom="fraco">
                          {[
                            `principal ${reais(b.valor)}`,
                            b.juros ? `juros ${reais(b.juros)}` : '',
                            b.multa ? `multa ${reais(b.multa)}` : '',
                            b.desconto ? `desconto ${reais(b.desconto)}` : '',
                            b.por ? `por ${b.por}` : '',
                            b.observacao ?? '',
                          ]
                            .filter(Boolean)
                            .join(' · ')}
                        </Texto>
                      </View>
                      <Texto variante="corpoForte">{reais(b.total)}</Texto>
                    </View>
                    {b.estornada ? <Selo texto={`Estornada por ${b.estornada_por ?? '—'} — ${b.motivo_estorno ?? ''}`} cor={COR_PAGAR} /> : null}
                    <View className="flex-row flex-wrap gap-2">
                      {b.comprovante ? (
                        <Botao titulo="Comprovante" icone="attach" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirArquivo(b.comprovante!, b.comprovante_nome ?? undefined)} />
                      ) : null}
                      {t.pode.estornar && !b.estornada ? (
                        <>
                          <Botao titulo="Corrigir" icone="create-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => router.push(`/modulo/financeiro/baixar?titulo=${t.id}&baixa=${b.id}` as Href)} />
                          <Botao titulo="Estornar" icone="arrow-undo-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setFolha({ estornar: b })} />
                        </>
                      ) : null}
                    </View>
                  </Cartao>
                ))}
              </View>
            ) : (
              <Texto variante="legenda" tom="fraco">
                Nada {pagar ? 'pago' : 'recebido'} ainda.
              </Texto>
            )}
          </Secao>

          {t.irmaos.length ? (
            <Secao titulo="Outras parcelas">
              <View className="gap-3">
                {t.irmaos.map((i) => (
                  <CartaoTitulo key={i.id} t={i} onPress={() => router.push(`/modulo/financeiro/titulo/${i.id}` as Href)} />
                ))}
              </View>
            </Secao>
          ) : null}

          {t.historico ? (
            <Secao titulo="Histórico">
              <Cartao style={{ padding: 14, gap: 10 }}>
                {t.historico.length ? (
                  t.historico.map((r) => (
                    <View key={r.id} className="flex-row gap-2">
                      <Icone nome="ellipse" tamanho={8} cor={cores.texto3} />
                      <View className="flex-1 gap-0.5">
                        <Texto variante="legenda">{`${r.usuario} · ${r.descricao}`}</Texto>
                        <Texto variante="legenda" tom="fraco">
                          {[dataHora(r.quando), r.ip].filter(Boolean).join(' · ')}
                        </Texto>
                      </View>
                    </View>
                  ))
                ) : (
                  <Texto variante="legenda" tom="fraco">
                    Sem registros.
                  </Texto>
                )}
              </Cartao>
            </Secao>
          ) : null}

          <FolhaTexto
            aberta={folha === 'cancelar'}
            titulo="Cancelar o título"
            rotulo="Motivo do cancelamento"
            explicacao="Título com baixa não se cancela: estorne a baixa antes."
            botao="Cancelar título"
            perigo
            carregando={cancelar.isPending}
            aoFechar={() => setFolha(null)}
            aoConfirmar={(motivo) => void avisarResultado(cancelar.mutateAsync(motivo), () => setFolha(null))}
          />
          <FolhaTexto
            aberta={folha != null && folha !== 'cancelar'}
            titulo="Estornar a baixa"
            rotulo="Motivo do estorno"
            explicacao="A baixa não some: fica estornada e o título volta a ficar em aberto."
            botao="Estornar"
            perigo
            carregando={estornar.isPending}
            aoFechar={() => setFolha(null)}
            aoConfirmar={(motivo) =>
              folha && folha !== 'cancelar' ? void avisarResultado(estornar.mutateAsync({ baixa: folha.estornar.id, motivo }), () => setFolha(null)) : undefined
            }
          />
        </>
      ) : null}
    </TelaModulo>
  );
}

function CopiarLinha({ rotulo, valor }: { rotulo: string; valor: string }) {
  return (
    <View className="gap-1">
      <Texto variante="rotulo" tom="fraco">
        {rotulo}
      </Texto>
      <View className="flex-row items-center gap-2">
        <Texto variante="corpo" className="flex-1" selectable>
          {valor}
        </Texto>
        <BotaoIcone
          icone="copy-outline"
          rotulo={`Copiar ${rotulo.toLowerCase()}`}
          onPress={() => {
            void Clipboard.setStringAsync(valor);
            Alert.alert('Copiado', `${rotulo} copiada.`);
          }}
        />
      </View>
    </View>
  );
}
