import { useQueryClient } from '@tanstack/react-query';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { LinhasRelatorio, NumerosDaLeitura, ResumoRelatorio } from '@/components/modulos/cartoes/conciliacao';
import { Aviso, baixarPlanilha, dataBR, EscolherComprovantes, Secao } from '@/components/modulos/cartoes/pecas';
import { Botao, BotaoIcone, Cartao, Pressionavel, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { chavesCartoes, useFaturaCartao } from '@/hooks/modulos/cartoes';
import { type ArquivoLocal, cartoes, type ConciliacaoCartao } from '@/services/modulos/cartoes';
import { reais } from '@/utils/dinheiro';
import { abrirNoPortal } from '@/utils/links';

/**
 * Conciliar a fatura de um cartão (/cartoes/<id>/fatura/): sobe o PDF do Itaú (vale o final deste cartão,
 * mesmo que a fatura traga vários) ou abre o cartão a partir da conciliação geral (?geral=1).
 */
export default function ConciliarCartao() {
  const { cartao: bruto, geral } = useLocalSearchParams<{ cartao: string; geral?: string }>();
  const id = Number(bruto) || 0;
  const daGeral = geral === '1';
  const consulta = useFaturaCartao(id, daGeral);
  const cliente = useQueryClient();
  const [pdf, setPdf] = useState<ArquivoLocal[]>([]);
  const [lendo, setLendo] = useState(false);
  const [lido, setLido] = useState<ConciliacaoCartao | null>(null);
  const dados = lido ?? consulta.data;
  const conc = dados?.conciliacao;

  async function ler() {
    if (!pdf[0]) return;
    setLendo(true);
    try {
      const r = await cartoes.lerFaturaCartao(id, pdf[0]);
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
      const r = await cartoes.limpar(id);
      setLido(null);
      void cliente.invalidateQueries({ queryKey: chavesCartoes.tudo });
      Alert.alert('Pronto', r.mensagem);
    } catch (e) {
      Alert.alert('Não deu certo', mensagemDoErro(e));
    }
  }

  return (
    <TelaModulo
      titulo="Conciliar fatura"
      subtitulo={dados ? `${dados.cartao.titulo} · final ${dados.cartao.last4}` : undefined}
      carregando={consulta.isPending}
      erro={consulta.error}
      aoAtualizar={() => (setLido(null), void consulta.refetch())}
      atualizando={consulta.isRefetching}
      esqueleto="detalhe"
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal(`/cartoes/${id}/fatura/`, 'Conciliar fatura')} />}>
      {dados ? (
        <>
          <Cartao style={{ padding: 16, gap: 12 }}>
            <Texto variante="legenda" tom="suave">
              Envie o PDF da fatura do Itaú. Vale o final {dados.cartao.last4}, mesmo que a fatura traga vários cartões. Nada é gravado: é uma conferência.
            </Texto>
            <EscolherComprovantes rotulo="Fatura (PDF)" arquivos={pdf} aoMudar={setPdf} maximo={1} soPdf />
            <Botao titulo="Ler e conciliar" icone="git-compare-outline" desativado={!pdf.length} carregando={lendo} onPress={() => void ler()} />
          </Cartao>

          {(lido?.avisos ?? []).map((a) => (
            <Aviso key={a} texto={a} />
          ))}

          {conc ? (
            <>
              <Secao titulo={`Fatura ${conc.referencia ? dataBR(conc.referencia).slice(3) : ''}`}>
                <Cartao style={{ padding: 16, gap: 10 }}>
                  <Texto variante="legenda" tom="suave">
                    {conc.arquivo ? `${conc.arquivo} · ` : ''}gastos do portal de {dataBR(conc.janela.de)} a {dataBR(conc.janela.ate)}
                    {conc.internacionais ? ` · ${conc.internacionais} lançamento(s) internacional(is)` : ''}
                  </Texto>
                  {conc.conferencia ? <NumerosDaLeitura leitura={conc.conferencia} /> : null}
                </Cartao>
                {conc.conferencia && !conc.conferencia.confere ? (
                  <Aviso texto="A soma dos lançamentos lidos não bateu com o total que a fatura declara para este final. Confira o relatório antes de usá-lo." cor={estado.perigo} />
                ) : null}
                <ResumoRelatorio r={conc.relatorio} />
                <View className="flex-row gap-2">
                  <Botao titulo="Exportar" icone="download-outline" variante="secundario" style={{ flex: 1 }} onPress={() => void baixarPlanilha(() => cartoes.linkFaturaCartao(id), 'Conciliação do cartão')} />
                  {dados.pode_limpar ? <Botao titulo="Limpar" icone="trash-outline" variante="fantasma" style={{ flex: 1 }} onPress={() => Alert.alert('Limpar a conciliação?', 'A leitura deste cartão sai da tela e da exportação.', [{ text: 'Cancelar', style: 'cancel' }, { text: 'Limpar', style: 'destructive', onPress: () => void limpar() }])} /> : null}
                </View>
              </Secao>

              {conc.outros_cartoes.length ? (
                <Secao titulo="Outros cartões desta fatura">
                  <Cartao style={{ padding: 4 }}>
                    {conc.outros_cartoes.map((o) => (
                      <Pressionavel
                        key={o.final}
                        disabled={!o.cartao}
                        escala={0.985}
                        style={{ padding: 12, gap: 2 }}
                        onPress={() => o.cartao && router.push(`/modulo/cartoes/conciliar?cartao=${o.cartao.id}&geral=1` as Href)}>
                        <View className="flex-row items-center justify-between gap-3">
                          <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                            Final {o.final} {o.nome ? `· ${o.nome}` : ''}
                          </Texto>
                          <Texto variante="legenda">{reais(o.total)}</Texto>
                        </View>
                        <Texto variante="legenda" tom="suave">
                          {o.cartao ? `${o.cartao.titulo} — toque para conciliar` : 'Sem cartão cadastrado no portal'}
                        </Texto>
                      </Pressionavel>
                    ))}
                  </Cartao>
                </Secao>
              ) : null}

              <Secao titulo="Lançamentos">
                <LinhasRelatorio r={conc.relatorio} />
              </Secao>
            </>
          ) : daGeral ? (
            <Aviso texto="A fatura geral não está mais guardada. Leia a fatura de novo na conciliação geral ou aqui." />
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
