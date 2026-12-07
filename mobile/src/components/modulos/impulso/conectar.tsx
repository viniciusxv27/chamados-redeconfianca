/** Peças do Conectar: cartão do conteúdo, situação da minha conclusão e item da entrega. */
import { View } from 'react-native';

import { abrirArquivo } from '@/components/modulos/comum';
import { dataCurta } from '@/components/modulos/impulso/comum';
import { Cartao, Icone, type NomeIcone, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { CartaoConteudo, ConclusaoConectar, ItemEntrega } from '@/services/modulos/impulso';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const ICONE_TIPO: Record<string, NomeIcone> = { CURSO: 'school-outline', VIDEO: 'play-circle-outline', POP: 'document-text-outline' };

export function situacao(c: ConclusaoConectar | null): { texto: string; cor: string } {
  if (!c || !c.concluido) return { texto: 'A fazer', cor: estado.info };
  if (c.aprovacao === 'APROVADA') return { texto: 'Aprovado', cor: estado.sucesso };
  if (c.aprovacao === 'RECUSADA') return { texto: 'Recusado — refaça', cor: estado.perigo };
  return { texto: 'Aguardando conferência', cor: estado.alerta };
}

/** O selo do card quando o status é de outra(s) pessoa(s) (impulso/views.py ``_status_do_card``). */
function situacaoDoCard(st: NonNullable<CartaoConteudo['status_card']>): { texto: string; cor: string } {
  if (st.total > 1) {
    const cor = st.estado === 'aprovado' ? estado.sucesso : st.estado === 'equipe' ? estado.alerta : estado.info;
    return { texto: `${st.aprovados}/${st.total} concluíram${st.aguardando ? ` · ${st.aguardando} aguardando` : ''}`, cor };
  }
  const base: Record<string, { texto: string; cor: string }> = {
    aprovado: { texto: 'Aprovado', cor: estado.sucesso },
    recusado: { texto: 'Recusado', cor: estado.perigo },
    aguardando: { texto: 'Aguardando conferência', cor: estado.alerta },
    falta_concluir: { texto: 'Falta concluir', cor: estado.alerta },
    pendente: { texto: 'Pendente', cor: estado.info },
  };
  const s = base[st.estado] ?? base.pendente!;
  return st.quem ? { texto: `${st.quem}: ${s.texto}`, cor: s.cor } : s;
}

export function CartaoConteudoConectar({ conteudo, onPress }: { conteudo: CartaoConteudo; onPress: () => void }) {
  const st = conteudo.status_card;
  // Conteúdo de outra pessoa (ou de várias): o status delas, não o meu (o gestor não fez o POP da Ana).
  const s = st && (st.quem || st.total > 1) ? situacaoDoCard(st) : situacao(conteudo.minha_conclusao);
  return (
    <Cartao onPress={onPress} acessibilidade={conteudo.titulo} style={{ padding: 16, flexDirection: 'row', gap: 14, alignItems: 'center' }}>
      <View style={{ width: 44, height: 44, borderRadius: 14, backgroundColor: comAlfa(marca[500], 0.12), alignItems: 'center', justifyContent: 'center' }}>
        <Icone nome={ICONE_TIPO[conteudo.tipo] ?? 'school-outline'} tamanho={22} cor={marca[500]} />
      </View>
      <View className="flex-1 gap-1">
        <Texto variante="corpoForte" numberOfLines={2}>
          {conteudo.titulo}
        </Texto>
        <View className="flex-row flex-wrap items-center gap-2">
          <Selo texto={s.texto} cor={s.cor} />
          <Texto variante="legenda" tom="fraco">
            {[conteudo.rotulo, conteudo.exige_entrega ? 'pede entrega' : null, conteudo.fim ? `até ${dataCurta(conteudo.fim)}` : null].filter(Boolean).join(' · ')}
          </Texto>
        </View>
      </View>
    </Cartao>
  );
}

const ICONE_ITEM: Record<ItemEntrega['especie'], NomeIcone> = { link: 'link-outline', video: 'videocam-outline', imagem: 'image-outline', documento: 'document-outline' };

/** Um item da entrega: toca para abrir dentro do app (arquivo no leitor, link no portal). */
export function ItemDaEntrega({ item, aoRemover }: { item: ItemEntrega; aoRemover?: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={() => item.link && void (item.especie === 'link' ? abrirNoPortal(item.link) : abrirArquivo(item.link, item.nome))}
      disabled={!item.link}
      accessibilityLabel={`Abrir ${item.nome}`}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 4 }}>
      <View style={{ width: 36, height: 36, borderRadius: 10, backgroundColor: comAlfa(marca[500], 0.12), alignItems: 'center', justifyContent: 'center' }}>
        <Icone nome={ICONE_ITEM[item.especie]} tamanho={18} cor={marca[500]} />
      </View>
      <Texto variante="legenda" numberOfLines={1} className="flex-1" style={{ color: cores.texto }}>
        {item.nome}
      </Texto>
      {aoRemover ? (
        <Pressionavel onPress={aoRemover} hitSlop={10} accessibilityLabel={`Tirar ${item.nome}`}>
          <Icone nome="trash-outline" tamanho={18} cor={estado.perigo} />
        </Pressionavel>
      ) : (
        <Icone nome="open-outline" tamanho={16} cor={cores.texto3} />
      )}
    </Pressionavel>
  );
}
