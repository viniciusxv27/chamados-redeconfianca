import { useQueryClient } from '@tanstack/react-query';
import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Indicador, mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { NumerosDaLeitura } from '@/components/modulos/cartoes/conciliacao';
import { Aviso, baixarPlanilha, dataBR, EscolherComprovantes, ROXO_CARTOES, Secao, SITUACOES } from '@/components/modulos/cartoes/pecas';
import { Botao, BotaoIcone, Cartao, Icone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { chavesCartoes, useFaturaGeral } from '@/hooks/modulos/cartoes';
import { type ArquivoLocal, cartoes, type RespostaGeral } from '@/services/modulos/cartoes';
import { reais } from '@/utils/dinheiro';
import { abrirNoPortal } from '@/utils/links';

/**
 * Conciliação geral (/cartoes/fatura/): uma fatura do Itaú com vários cartões — cada final é casado com o
 * cartão do portal de mesmo final. Só quem cuida dos cartões. A leitura fica guardada para abrir cada cartão
 * e exportar sem subir o PDF de novo.
 */
export default function FaturaGeral() {
  const consulta = useFaturaGeral();
  const cliente = useQueryClient();
  const [pdf, setPdf] = useState<ArquivoLocal[]>([]);
  const [lendo, setLendo] = useState(false);
  const [lido, setLido] = useState<RespostaGeral | null>(null);
  const dados = lido ?? consulta.data;
  const g = dados?.geral;

  async function ler() {
    if (!pdf[0]) return;
    setLendo(true);
    try {
      const r = await cartoes.lerFaturaGeral(pdf[0]);
      setLido(r);
      setPdf([]);
      void cliente.invalidateQueries({ queryKey: chavesCartoes.tudo });
      if (r.avisos.length) Alert.alert('Confira', r.avisos.join('\n\n'));
    } catch (e) {
      Alert.alert('Não deu para ler a fatura', mensagemDoErro(e));
    } finally {
      setLendo(false);
    }
  }

  async function limpar() {
    try {
      const r = await cartoes.limpar();
      setLido(null);
      await cliente.invalidateQueries({ queryKey: chavesCartoes.tudo });
      Alert.alert('Pronto', r.mensagem);
    } catch (e) {
      Alert.alert('Não deu certo', mensagemDoErro(e));
    }
  }

  return (
    <TelaModulo
      titulo="Conciliação geral"
      subtitulo={g ? `Fatura ${dataBR(g.referencia).slice(3)}${g.vencimento ? ` · vence ${dataBR(g.vencimento)}` : ''}` : 'Fatura do Itaú com vários cartões'}
      carregando={consulta.isPending}
      erro={consulta.error}
      aoAtualizar={() => (setLido(null), void consulta.refetch())}
      atualizando={consulta.isRefetching}
      esqueleto="painel"
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal('/cartoes/fatura/', 'Conciliação geral')} />}>
      {dados ? (
        <>
          <Cartao style={{ padding: 16, gap: 12 }}>
            <Texto variante="legenda" tom="suave">
              {g ? 'Para trocar de fatura, envie outro PDF.' : 'Envie o PDF da fatura do Itaú. Cada final é conciliado no cartão do portal com o mesmo final; internacional e IOF entram no cartão de cada um.'}
            </Texto>
            <EscolherComprovantes rotulo="Fatura (PDF)" arquivos={pdf} aoMudar={setPdf} maximo={1} soPdf />
            <Botao titulo="Ler a fatura" icone="document-text-outline" desativado={!pdf.length} carregando={lendo} onPress={() => void ler()} />
          </Cartao>

          {(lido?.avisos ?? []).map((a) => (
            <Aviso key={a} texto={a} />
          ))}

          {g ? (
            <>
              <View className="flex-row flex-wrap gap-3">
                <Indicador rotulo="Total lido" valor={reais(g.total_lido)} detalhe={g.total_declarado == null ? 'Total da fatura não encontrado' : g.confere_total ? 'Bate com a fatura' : `Fatura declara ${reais(g.total_declarado)}`} icone="document-text-outline" cor={g.confere_total ? estado.sucesso : estado.alerta} />
                <Indicador rotulo="Conciliado" valor={`${g.percentual_conciliado.toLocaleString('pt-BR')}%`} detalhe={reais(g.total_conferido)} icone="checkmark-done-outline" cor={ROXO_CARTOES} />
                <Indicador rotulo="Lançado no portal" valor={reais(g.total_portal)} icone="wallet-outline" cor={ROXO_CARTOES} />
                <Indicador rotulo="Sem cartão no portal" valor={reais(g.total_nao_cadastrados)} icone="help-circle-outline" cor={g.total_nao_cadastrados ? estado.perigo : estado.sucesso} />
              </View>
              <View className="flex-row gap-2">
                <Botao titulo="Exportar" icone="download-outline" variante="secundario" style={{ flex: 1 }} onPress={() => void baixarPlanilha(cartoes.linkFaturaGeral, 'Conciliação geral')} />
                {dados.pode_limpar ? (
                  <Botao
                    titulo="Limpar"
                    icone="trash-outline"
                    variante="fantasma"
                    style={{ flex: 1 }}
                    onPress={() => Alert.alert('Limpar a conciliação?', 'A fatura lida sai da tela e da exportação.', [{ text: 'Cancelar', style: 'cancel' }, { text: 'Limpar', style: 'destructive', onPress: () => void limpar() }])}
                  />
                ) : null}
              </View>

              <Secao titulo={`Cartões da fatura (${g.finais.length})`}>
                {g.finais.map((f) => (
                  <Cartao key={f.final} onPress={f.cartao ? () => router.push(`/modulo/cartoes/conciliar?cartao=${f.cartao!.id}&geral=1` as Href) : undefined} style={{ padding: 14, gap: 10 }}>
                    <View className="flex-row items-center justify-between gap-3">
                      <View className="flex-1">
                        <Texto variante="corpoForte" numberOfLines={1}>
                          Final {f.final}
                          {f.leitura?.nome ? ` · ${f.leitura.nome}` : ''}
                        </Texto>
                        <Texto variante="legenda" tom="suave" numberOfLines={1}>
                          {f.cartao ? `${f.cartao.titulo} · ${f.cartao.responsavel?.nome ?? '—'}` : 'Sem cartão com este final no portal'}
                        </Texto>
                      </View>
                      {f.cartao ? <Icone nome="chevron-forward" tamanho={18} cor={ROXO_CARTOES} /> : <Selo texto="Não cadastrado" cor={estado.perigo} />}
                    </View>
                    {f.ambiguo ? <Aviso texto={`Mais de um cartão com o final ${f.final}: usei ${f.cartao?.titulo}.`} /> : null}
                    {f.leitura ? <NumerosDaLeitura leitura={f.leitura} /> : null}
                    {f.relatorio ? (
                      <View className="flex-row flex-wrap gap-3">
                        <Texto variante="legenda">Conciliado {f.relatorio.percentual_conciliado.toLocaleString('pt-BR')}%</Texto>
                        {(['divergente', 'nao_lancado', 'sem_cobranca'] as const).map((s) =>
                          f.relatorio!.contagem[s] ? (
                            <Texto key={s} variante="legenda" style={{ color: SITUACOES[s].cor }}>
                              {SITUACOES[s].rotulo}: {f.relatorio!.contagem[s]}
                            </Texto>
                          ) : null,
                        )}
                      </View>
                    ) : null}
                  </Cartao>
                ))}
              </Secao>

              {g.fora_da_fatura.length ? (
                <Secao titulo="Cartões ativos fora desta fatura">
                  <Cartao style={{ padding: 16, gap: 6 }}>
                    {g.fora_da_fatura.map((c) => (
                      <Texto key={c.id} variante="legenda" tom="suave">
                        {c.titulo} · final {c.last4} · {c.responsavel?.nome ?? '—'}
                      </Texto>
                    ))}
                  </Cartao>
                </Secao>
              ) : null}
            </>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
