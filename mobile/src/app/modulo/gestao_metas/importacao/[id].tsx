/**
 * Conferir uma importação (/gestao-metas/importacoes/<id>/): a prévia que a view do portal montou —
 * o realizado por mês, loja e pilar (com o que já está gravado ao lado), as metas da Vivo ou o resumo
 * da planilha antiga. Quem edita grava ("Conferi — gravar") ou descarta.
 */
import * as Haptics from 'expo-haptics';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, Platform, ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Aviso, COR_STATUS_IMPORTACAO, num } from '@/components/modulos/gestao_metas/gestao';
import { Botao, Campo, Cartao, Chip, Entrada, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useDecidirImportacao, useImportacao } from '@/hooks/modulos/gestao_metas';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { Importacao, LinhaPrevia } from '@/services/modulos/gestao_metas';
import { dataHora } from '@/utils/formatar';

function CartaoLinha({ linha, pilares, vivo }: { linha: LinhaPrevia; pilares: Importacao['pilares']; vivo?: boolean }) {
  const cores = useCores();
  return (
    <Cartao style={{ padding: 14, gap: 8 }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
          {linha.nome}
        </Texto>
        {linha.reconhecida ? null : <Selo texto="não reconhecida" cor={estado.perigo} />}
      </View>
      {pilares.map((p) => {
        const c = linha.pilares[p.valor];
        if (!c) return null;
        // Fixa é quantidade (templates/gestao_metas/importacao.html, 01/12/2026): só a contagem, sem a receita.
        const fixa = p.valor === 'fixa' && !vivo;
        const gravado = fixa ? c.atual_qtd != null : c.atual != null;
        return (
          <View key={p.valor} className="flex-row items-start gap-2" style={{ borderTopWidth: 1, borderTopColor: cores.borda, paddingTop: 6 }}>
            <Texto variante="legenda" tom="suave" style={{ width: 92 }}>
              {p.rotulo}
            </Texto>
            <View className="flex-1 items-end">
              <Texto variante="corpoForte">
                {fixa ? `${num(c.qtd, 0)}${c.tv ? ` (TV ${num(c.tv, 0)})` : ''}` : num(c.valor, vivo ? 1 : 2)}
              </Texto>
              {gravado ? (
                <Texto variante="legenda" tom="fraco">
                  gravado: {fixa ? num(c.atual_qtd, 0) : num(c.atual, vivo ? 1 : 2)}
                </Texto>
              ) : null}
            </View>
          </View>
        );
      })}
    </Cartao>
  );
}

export default function ConferirImportacao() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data, isPending, error, refetch, isRefetching } = useImportacao(Number(id));
  const decidir = useDecidirImportacao(Number(id));
  const [mes, setMes] = useState<string | null>(null);
  const [busca, setBusca] = useState('');

  function confirmar(acao: 'aplicar' | 'descartar') {
    const titulo = acao === 'aplicar' ? 'Gravar a importação?' : 'Descartar a importação?';
    const texto = acao === 'aplicar' ? 'Os valores conferidos são gravados no módulo.' : 'Nada desta prévia é gravado.';
    Alert.alert(titulo, texto, [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: acao === 'aplicar' ? 'Conferi — gravar' : 'Descartar',
        style: acao === 'aplicar' ? 'default' : 'destructive',
        onPress: () =>
          decidir.mutate(acao, {
            onSuccess: (r) => {
              if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
              Alert.alert('Pronto', r.mensagem);
              if (r.competencia) router.replace({ pathname: '/modulo/gestao_metas/[codigo]', params: { codigo: r.competencia } } as unknown as Href);
              else router.back();
            },
            onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
          }),
      },
    ]);
  }

  const termo = busca.trim().toLowerCase();
  const filtrar = (linhas: LinhaPrevia[]) => (termo ? linhas.filter((l) => l.nome.toLowerCase().includes(termo)) : linhas);
  const grade = data?.grades?.find((g) => g.mes === mes) ?? data?.grades?.[0];

  return (
    <TelaModulo
      titulo={data?.tipo_nome ?? 'Importação'}
      subtitulo={data ? [data.arquivo, data.competencia_rotulo ? `competência ${data.competencia_rotulo}` : null].filter(Boolean).join(' · ') : 'Conferir antes de gravar'}
      carregando={isPending}
      erro={data ? undefined : error}
      aoAtualizar={refetch}
      atualizando={isRefetching}>
      {data ? (
        <>
          <View className="flex-row flex-wrap items-center gap-2">
            <Selo texto={data.status_nome} cor={COR_STATUS_IMPORTACAO[data.status] ?? '#6B7280'} />
            <Texto variante="legenda" tom="fraco" className="flex-1">
              {[dataHora(data.criado_em), data.criado_por].filter(Boolean).join(' · ')}
            </Texto>
          </View>
          {data.resumo ? (
            <Texto variante="legenda" tom="suave">
              {data.resumo}
            </Texto>
          ) : null}

          {data.status === 'PREVIA' && data.pode_editar ? (
            <View className="flex-row gap-2">
              <Botao titulo="Descartar" variante="secundario" icone="close" larguraTotal={false} style={{ flex: 1 }} onPress={() => confirmar('descartar')} desativado={decidir.isPending} />
              <Botao titulo="Conferi — gravar" icone="checkmark" larguraTotal={false} style={{ flex: 1.4 }} onPress={() => confirmar('aplicar')} carregando={decidir.isPending} />
            </View>
          ) : null}

          {data.aviso_mes ? <Aviso tom="perigo" icone="calendar-outline" texto={`${data.aviso_mes} Confira antes de aplicar.`} /> : null}
          {data.nao_reconhecidas.length ? (
            <Aviso tom="aviso" icone="storefront-outline" texto={`Lojas que não reconheci (ficam de fora): ${data.nao_reconhecidas.join(', ')}. Inclua o nome em "Outros nomes" em Lojas e suba de novo.`} />
          ) : null}
          {data.aviso_fixa ? <Aviso tom="aviso" icone="information-circle-outline" texto={data.aviso_fixa} /> : null}
          {data.falhas.length ? <Aviso tom="perigo" texto={`Meses que o banco não devolveu: ${data.falhas.join(' · ')}`} /> : null}
          {data.ignoradas.length ? (
            <Cartao style={{ padding: 14, gap: 4 }}>
              <Texto variante="corpoForte">Linhas que não entram na conta</Texto>
              {data.ignoradas.map((ig) => (
                <Texto key={ig.motivo} variante="legenda" tom="suave">
                  {ig.n} · {ig.motivo}
                </Texto>
              ))}
            </Cartao>
          ) : null}

          {data.grades?.length || data.linhas_vivo?.length ? <Campo icone="search" placeholder="Buscar loja…" value={busca} onChangeText={setBusca} autoCorrect={false} /> : null}

          {data.grades?.length ? (
            <>
              {data.grades.length > 1 ? (
                <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginHorizontal: -20 }} contentContainerStyle={{ paddingHorizontal: 20, gap: 8 }}>
                  {data.grades.map((g) => (
                    <Chip key={g.mes} rotulo={g.rotulo} ativo={grade?.mes === g.mes} onPress={() => setMes(g.mes)} />
                  ))}
                </ScrollView>
              ) : null}
              {grade ? (
                <>
                  <Texto variante="titulo3">{grade.rotulo.charAt(0).toUpperCase() + grade.rotulo.slice(1)}</Texto>
                  {data.pilares.some((p) => p.valor === 'fixa') ? (
                    <Texto variante="legenda" tom="fraco">
                      Fixa em quantidade (TV).
                    </Texto>
                  ) : null}
                  {filtrar(grade.linhas).map((l, i) => (
                    <Entrada key={l.nome} indice={i < 6 ? i : 0}>
                      <CartaoLinha linha={l} pilares={data.pilares} />
                    </Entrada>
                  ))}
                </>
              ) : null}
            </>
          ) : null}

          {data.linhas_vivo?.length ? (
            <>
              {filtrar(data.linhas_vivo).map((l, i) => (
                <Entrada key={l.nome} indice={i < 6 ? i : 0}>
                  <CartaoLinha linha={l} pilares={data.pilares} vivo />
                </Entrada>
              ))}
              <Texto variante="legenda" tom="fraco">
                Aba lida: {data.aba ?? '—'}. Fixa da Vivo é em quantidade.
              </Texto>
            </>
          ) : null}

          {data.planilha ? (
            <>
              <Cartao style={{ padding: 16, gap: 8 }}>
                <Texto variante="titulo3">O que entra</Texto>
                <Texto variante="legenda" tom="suave">
                  • Competência {data.planilha.mes}: {data.planilha.n_vivo} meta(s) Vivo e {data.planilha.n_metas} meta(s) já digitadas.
                </Texto>
                <Texto variante="legenda" tom="suave">
                  • {data.planilha.mes_anterior} entra como competência fechada com {data.planilha.n_anteriores} meta(s) (a “meta mês anterior” da planilha), se ainda não existir.
                </Texto>
                <Texto variante="legenda" tom="suave">
                  • Realizado de {data.planilha.primeiro_mes ?? '—'} a {data.planilha.ultimo_mes ?? '—'}: {data.planilha.por_pilar.map((p) => `${p.rotulo} ${p.n}`).join(' · ')} valores.
                </Texto>
                <Texto variante="legenda" tom="suave">
                  • {data.planilha.lojas.length} loja(s)
                  {data.planilha.novas_lojas.length ? `, das quais novas: ${data.planilha.novas_lojas.join(', ')}` : ''}. Lojas fora da planilha e sem venda nenhuma ficam desativadas.
                </Texto>
                <Texto variante="legenda" tom="suave">
                  • {data.substituir ? 'Substitui o que já está gravado.' : 'Só preenche o que está vazio.'}
                </Texto>
              </Cartao>
              <Cartao style={{ padding: 14, gap: 6 }}>
                {data.planilha.lojas.map((l, i) => (
                  <View key={`${l.nome}-${i}`} className="flex-row gap-2">
                    <Texto variante="legenda" tom="fraco" style={{ width: 26 }}>
                      {i + 1}
                    </Texto>
                    <Texto variante="legenda" className="flex-1">
                      {l.nome}
                    </Texto>
                    <Texto variante="legenda" tom="suave" className="flex-1" numberOfLines={1}>
                      {l.pdv_vivo ?? '—'}
                    </Texto>
                  </View>
                ))}
              </Cartao>
            </>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
