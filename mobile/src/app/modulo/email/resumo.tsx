import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { Indicador, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { COR_EMAIL, dataCurta, irParaEscrever, nomeDe } from '@/components/modulos/email/pecas';
import { Cartao, Icone, Pressionavel, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useResumo, useVigiarReconexao } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import type { ResumoMensagem } from '@/services/modulos/email';
import { tamanhoArquivo } from '@/utils/formatar';

const DIAS_CURTOS = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];

/** Visão geral da caixa (webmail cliente.resumo): números, 14 dias, quem mais escreve, importantes e não lidas. */
export default function ResumoEmail() {
  const cores = useCores();
  const consulta = useResumo();
  useVigiarReconexao(consulta.error);
  const r = consulta.data;
  const maior = Math.max(1, ...(r?.serie ?? []).map((d) => d.total));

  return (
    <TelaModulo
      titulo="Visão geral"
      subtitulo="Caixa de entrada"
      esqueleto="painel"
      carregando={consulta.isPending}
      erro={consulta.error}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}>
      {r ? (
        <>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12 }}>
            <Indicador rotulo="Não lidas" valor={String(r.nao_lidas)} icone="mail-unread-outline" cor={COR_EMAIL} />
            <Indicador rotulo="Chegaram hoje" valor={String(r.hoje)} icone="today-outline" />
            <Indicador rotulo="Importantes" valor={String(r.sinalizadas)} icone="star-outline" cor="#F59E0B" />
            <Indicador rotulo="Na caixa de entrada" valor={String(r.total)} icone="file-tray-full-outline" cor="#6366F1" />
          </View>

          {r.quota ? (
            <Cartao style={{ padding: 18, gap: 10 }}>
              <Texto variante="corpoForte">Espaço da caixa</Texto>
              <View style={{ height: 10, borderRadius: 5, backgroundColor: cores.superficie3, overflow: 'hidden' }}>
                <View style={{ width: `${Math.min(100, r.quota.pct)}%`, height: '100%', backgroundColor: r.quota.pct > 90 ? '#EF4444' : marca[500] }} />
              </View>
              <Texto variante="legenda" tom="suave">
                {tamanhoArquivo(r.quota.usado)} de {tamanhoArquivo(r.quota.limite)} ({r.quota.pct}%)
              </Texto>
            </Cartao>
          ) : null}

          <Cartao style={{ padding: 18, gap: 12 }}>
            <Texto variante="corpoForte">Recebidas nos últimos 14 dias</Texto>
            <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: 4, height: 110 }}>
              {r.serie.map((d) => (
                <View key={d.dia} style={{ flex: 1, alignItems: 'center', gap: 4 }}>
                  <Texto variante="legenda" tom="fraco" style={{ fontSize: 9, lineHeight: 11 }}>
                    {d.total ? String(d.total) : ''}
                  </Texto>
                  <View style={{ width: '100%', height: Math.max(2, (d.total / maior) * 80), borderRadius: 4, backgroundColor: d.total ? marca[500] : cores.superficie3 }} />
                  <Texto variante="legenda" tom="fraco" style={{ fontSize: 9, lineHeight: 11 }}>
                    {DIAS_CURTOS[new Date(`${d.dia}T12:00:00`).getDay()]}
                  </Texto>
                </View>
              ))}
            </View>
          </Cartao>

          {r.remetentes.length ? (
            <Cartao style={{ paddingHorizontal: 18, paddingVertical: 8 }}>
              <Texto variante="corpoForte" style={{ paddingTop: 10 }}>
                Quem mais escreveu (30 dias)
              </Texto>
              {r.remetentes.map((p) => (
                <Pressionavel key={p.email} onPress={() => irParaEscrever({ para: p.email })} escala={0.99}>
                  <LinhaValor rotulo={p.nome ? `${p.nome} · ${p.email}` : p.email} valor={String(p.total)} />
                </Pressionavel>
              ))}
            </Cartao>
          ) : null}

          <Bloco titulo="Importantes" icone="star" cor="#F59E0B" lista={r.importantes} vazio="Nenhuma mensagem marcada como Importante." />
          <Bloco titulo="Não lidas mais recentes" icone="mail-unread" cor={COR_EMAIL} lista={r.recentes} vazio="Tudo lido por aqui." />
        </>
      ) : null}
    </TelaModulo>
  );
}

function Bloco({ titulo, icone, cor, lista, vazio }: { titulo: string; icone: 'star' | 'mail-unread'; cor: string; lista: ResumoMensagem[]; vazio: string }) {
  const cores = useCores();
  return (
    <Cartao style={{ padding: 18, gap: 4 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, paddingBottom: 6 }}>
        <Icone nome={icone} tamanho={16} cor={cor} />
        <Texto variante="corpoForte">{titulo}</Texto>
      </View>
      {lista.length ? (
        lista.map((m) => (
          <Pressionavel
            key={m.uid}
            escala={0.99}
            onPress={() => router.push({ pathname: '/modulo/email/[uid]' as Href as never, params: { uid: String(m.uid), pasta: 'INBOX' } })}
            style={{ paddingVertical: 8, borderTopWidth: 1, borderTopColor: cores.bordaSuave, gap: 2 }}>
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <Texto variante="legenda" numberOfLines={1} className="flex-1" style={{ fontWeight: m.lida ? '400' : '700' }}>
                {nomeDe(m.de)}
              </Texto>
              <Texto variante="legenda" tom="fraco">
                {dataCurta(m.data)}
              </Texto>
            </View>
            <Texto variante="legenda" tom="suave" numberOfLines={1}>
              {m.assunto}
            </Texto>
          </Pressionavel>
        ))
      ) : (
        <Texto variante="legenda" tom="fraco">
          {vazio}
        </Texto>
      )}
    </Cartao>
  );
}
