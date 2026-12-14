/** Peças das Rescisões: cores de etapa e prazo, cartão do painel e busca do colaborador. */
import { type Href, router } from 'expo-router';
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { dataBR } from '@/components/modulos/cartoes/pecas';
import { mensagemDoErro } from '@/components/modulos/comum';
import { Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useColaboradoresRescisao } from '@/hooks/modulos/rescisoes';
import type { Cartao as CartaoRescisao, Colaborador, Prazo } from '@/services/modulos/rescisoes';
import { reais } from '@/utils/dinheiro';

export const ROSA_RESCISAO = '#E11D48';
const CINZA = '#64748B';
export const COR_ETAPA: Record<string, string> = {
  RASCUNHO: CINZA,
  DEVOLVIDA: estado.perigo,
  APROVACAO: '#4F46E5',
  PAGAMENTO: '#D97706',
  FINALIZACAO: '#0284C7',
  ENCERRADA: estado.sucesso,
  CANCELADA: CINZA,
};

export const corDoPrazo = (p: Pick<Prazo, 'cumprido' | 'situacao'>) => (p.cumprido ? estado.sucesso : p.situacao === 'vencido' ? estado.perigo : p.situacao === 'vencendo' ? estado.alerta : CINZA);

export function CartaoDaRescisao({ r }: { r: CartaoRescisao }) {
  const prazo = r.etapa ?? r.pagamento;
  return (
    <Cartao
      onPress={() => router.push(`/modulo/rescisoes/${r.id}` as Href)}
      acessibilidade={`Rescisão de ${r.nome}, ${r.status_nome}`}
      style={{ padding: 16, gap: 8, ...(r.aberta && r.pior !== 'ok' ? { borderLeftWidth: 4, borderLeftColor: r.pior === 'vencido' ? estado.perigo : estado.alerta } : null) }}>
      <View className="flex-row items-start justify-between gap-3">
        <Texto variante="corpoForte" className="flex-1" numberOfLines={2}>
          {r.nome}
        </Texto>
        <Texto variante="corpoForte">{reais(r.valor)}</Texto>
      </View>
      <Texto variante="legenda" tom="suave">
        {`${r.filial} · ${r.motivo} · saída ${dataBR(r.desligamento)}`}
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={r.status_nome} cor={COR_ETAPA[r.status] ?? CINZA} />
        {r.aberta ? <Selo texto={`${prazo.rotulo}: ${dataBR(prazo.data)}${prazo.cumprido ? '' : ` (${prazo.texto})`}`} cor={corDoPrazo(prazo)} ponto={false} /> : null}
      </View>
      {r.aberta && r.travando.length ? (
        <Texto variante="legenda" tom="fraco" numberOfLines={2}>
          {`Com ${r.travando_com || 'a equipe'}: ${r.travando.join(' ')}`}
        </Texto>
      ) : null}
    </Cartao>
  );
}

/** Busca por nome ou CPF no cadastro (só o DP recebe os dados). */
export function BuscaColaborador({ aoEscolher }: { aoEscolher: (c: Colaborador) => void }) {
  const [texto, setTexto] = useState('');
  const [q, setQ] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setQ(texto.trim()), 350);
    return () => clearTimeout(t);
  }, [texto]);
  const busca = useColaboradoresRescisao(q);
  return (
    <View className="gap-3">
      <Campo rotulo="Colaborador" icone="search" placeholder="Nome ou CPF" value={texto} onChangeText={setTexto} autoCorrect={false} />
      {busca.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(busca.error)}
        </Texto>
      ) : null}
      {q.length >= 2
        ? (busca.data ?? []).map((c) => (
            <Cartao key={c.id} onPress={() => aoEscolher(c)} style={{ padding: 12 }} acessibilidade={`Escolher ${c.nome}`}>
              <Texto variante="corpoForte">{c.nome}</Texto>
              <Texto variante="legenda" tom="suave">
                {[c.cargo, c.filial_nome, c.ativo ? '' : 'inativo'].filter(Boolean).join(' · ')}
              </Texto>
            </Cartao>
          ))
        : null}
      {q.length >= 2 && busca.data && !busca.data.length ? (
        <Texto variante="legenda" tom="fraco">
          Ninguém encontrado.
        </Texto>
      ) : null}
    </View>
  );
}
