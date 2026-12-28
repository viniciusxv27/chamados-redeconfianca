/** Peças da Missão Guardião: filtro de pessoa/mês, cores de nível e pilar, ícones das missões, cartão da agenda. */
import { useLocalSearchParams } from 'expo-router';
import { type ReactNode, useState } from 'react';
import { ScrollView, View } from 'react-native';

import { Cartao, Chip, Icone, type NomeIcone, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { CartaoMissao, Guardiao, Opcao, StatusMissao } from '@/services/modulos/rotina_adm';
import { abrirNoPortal } from '@/utils/links';

import { dataCurta, ir, numero, texto } from './pecas';

export const COR_PILAR: Record<string, string> = { PREVENIR: '#0EA5E9', PROTEGER: '#0D9488', GARANTIR: '#7C3AED' };
export const COR_NIVEL: Record<string, string> = { evolucao: '#F59E0B', avancada: estado.info, cumprida: estado.sucesso, excelencia: '#7C3AED' };
export const ICONE_NIVEL: Record<string, NomeIcone> = {
  evolucao: 'trending-up-outline',
  avancada: 'locate-outline',
  cumprida: 'checkmark-circle-outline',
  excelencia: 'star-outline',
};
export const ICONE_MISSAO: Record<string, NomeIcone> = {
  renova: 'repeat-outline',
  checklojas: 'clipboard-outline',
  melhoria: 'bulb-outline',
  evolucao: 'school-outline',
  lvut: 'cube-outline',
  recuperacao: 'sync-outline',
  fiscal: 'receipt-outline',
  agenda: 'calendar-outline',
  estoque_total: 'lock-closed-outline',
  organizacao: 'storefront-outline',
  assiduidade: 'time-outline',
};
export const COR_STATUS_MISSAO: Record<StatusMissao, string> = { cumprida: estado.sucesso, parcial: estado.info, perdida: estado.perigo, pendente: '#6B7280' };
export const COR_COLUNA: Record<CartaoMissao['status'], string> = { ATRIBUIDA: '#6B7280', EM_ACAO: estado.info, CUMPRIDA: estado.sucesso };

/** Mês homologado com a pontuação guardada diferente da conta de hoje (o aviso do _base.html da web). */
export function AvisoHomologado({ g }: { g: Pick<Guardiao, 'homologado_difere' | 'homologado_em' | 'homologado_total'> }) {
  if (!g.homologado_difere) return null;
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 14, borderRadius: 12, borderWidth: 1, borderColor: estado.info }}>
      <Icone nome="lock-closed-outline" tamanho={20} cor={estado.info} />
      <Texto variante="legenda" className="flex-1" style={{ color: estado.info }}>
        Este mês foi homologado em {dataCurta(g.homologado_em ?? null)} com {g.homologado_total} pontos: é o que vale para o ranking. Abaixo, a conta com os dados de hoje.
      </Texto>
    </View>
  );
}

/** Pessoa, loja e mês da Missão Guardião: vêm da rota e mudam na tela (Gestor escolhe a pessoa; quem atende mais de uma, a loja). */
export function useFiltroGuardiao() {
  const p = useLocalSearchParams<{ pessoa?: string; mes?: string; loja?: string }>();
  const [pessoa, setPessoa] = useState<number | null>(numero(p.pessoa));
  const [mes, setMes] = useState<string | null>(texto(p.mes));
  const [loja, setLoja] = useState<number | null>(numero(p.loja));
  return { pessoa, setPessoa, mes, setMes, loja, setLoja };
}

/** A loja que vai nos registros: só quando a pessoa atende mais de uma (com uma só o servidor já sabe). */
export function lojaDoRegistro(g: Pick<Guardiao, 'loja' | 'lojas'> | null | undefined) {
  return g?.lojas?.length ? g.loja?.id : undefined;
}

/** Abre outra aba da Missão Guardião levando a pessoa, a loja e o mês. */
export function irGuardiao(aba: '' | 'missoes' | 'lvut' | 'agenda' | 'destaque', g: Pick<Guardiao, 'pessoa' | 'mes' | 'gestor' | 'loja' | 'lojas'> | null) {
  ir(`/modulo/rotina_adm/guardiao${aba ? `/${aba}` : ''}`, g ? { pessoa: g.gestor ? g.pessoa.id : null, mes: g.mes, loja: lojaDoRegistro(g) ?? null } : {});
}

export function FiltroGuardiao({
  guardioes,
  pessoa,
  aoPessoa,
  lojas,
  loja,
  aoLoja,
  meses,
  mes,
  aoMes,
}: {
  guardioes?: { id: number; nome: string; detalhe?: string }[];
  pessoa: number | null;
  aoPessoa: (id: number) => void;
  lojas?: { id: number; nome: string }[];
  loja?: number | null;
  aoLoja?: (id: number) => void;
  meses: Opcao[];
  mes: string;
  aoMes: (m: string) => void;
}) {
  return (
    <View className="gap-3">
      {guardioes ? <Seletor rotulo="Guardião" placeholder="Escolha o Guardião" itens={guardioes} valor={pessoa} aoEscolher={aoPessoa} /> : null}
      {lojas?.length && aoLoja ? <Seletor rotulo="Loja" placeholder="Escolha a loja" itens={lojas} valor={loja ?? null} aoEscolher={aoLoja} /> : null}
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
        {meses.map((m) => (
          <Chip key={m.valor} rotulo={m.nome} ativo={m.valor === mes} onPress={() => aoMes(m.valor)} />
        ))}
      </ScrollView>
    </View>
  );
}

/** Com mais de uma loja: os pontos da tela são da escolhida e o ranking é a média delas (o aviso do _base.html da web). */
export function AvisoLojaExtra({ g }: { g: Pick<Guardiao, 'loja' | 'lojas' | 'loja_do_ranking' | 'media_lojas'> }) {
  if (!g.lojas?.length || !g.loja || (!g.media_lojas && g.loja.id === g.loja_do_ranking?.id)) return null;
  const media = g.media_lojas;
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 14, borderRadius: 12, borderWidth: 1, borderColor: estado.info }}>
      <Icone nome="storefront-outline" tamanho={20} cor={estado.info} />
      <Texto variante="legenda" className="flex-1" style={{ color: estado.info }}>
        {`As tarefas e os pontos abaixo são da ${g.loja.nome}. `}
        {media
          ? `No ranking vale a média das lojas: ${media.lojas.map((l) => `${l.nome} ${l.total_txt}`).join(' · ')} → ${media.total_txt} pontos.`
          : g.loja_do_ranking
            ? `No ranking deste mês valem os pontos da loja principal, ${g.loja_do_ranking.nome}.`
            : 'Para entrar no ranking, o setor principal precisa ser uma loja.'}
      </Texto>
    </View>
  );
}

/** Um cartão da Agenda de Missões (o que leva a outra aba vira toque). */
export function CartaoAgenda({ c, g, acoes }: { c: CartaoMissao; g: Guardiao; acoes?: ReactNode }) {
  const cores = useCores();
  const abrir =
    c.destino === 'lvut'
      ? () => irGuardiao('lvut', g)
      : c.destino === 'missoes'
        ? () => irGuardiao('missoes', g)
        : c.destino === 'portal' && c.link
          ? () => void abrirNoPortal(c.link)
          : undefined;
  return (
    <Cartao onPress={abrir} acessibilidade={c.titulo} style={{ padding: 12, gap: 8, borderLeftWidth: 4, borderLeftColor: c.atrasada ? estado.perigo : COR_COLUNA[c.status] }}>
      <View className="flex-row items-start gap-2">
        <Texto variante="corpoForte" className="flex-1">
          {c.titulo}
        </Texto>
        {c.status === 'CUMPRIDA' ? <Icone nome="checkmark-circle" tamanho={20} cor={estado.sucesso} /> : null}
      </View>
      <View className="flex-row items-center gap-2">
        <Texto variante="legenda" tom="suave" className="flex-1">
          {c.tipo}
        </Texto>
        {c.atrasada ? <Selo texto={`Atrasada · ${dataCurta(c.prazo)}`} cor={estado.perigo} /> : <Texto variante="legenda" style={{ color: cores.texto3 }}>{c.prazo ? `até ${dataCurta(c.prazo)}` : ''}</Texto>}
      </View>
      {acoes}
    </Cartao>
  );
}
