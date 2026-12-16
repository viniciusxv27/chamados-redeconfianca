import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { COR_NIVEL, COR_PILAR, FiltroGuardiao, ICONE_NIVEL, useFiltroGuardiao } from '@/components/modulos/rotina_adm/guardiao';
import { BarraProgresso, COR_ROTINA, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Cartao, EstadoVazio, Icone, Texto } from '@/components/ui';
import { useDestaque, useGuardiao } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import type { LinhaDestaque } from '@/services/modulos/rotina_adm';

const MEDALHA = ['#F5B301', '#9CA3AF', '#C2763A'];

/** Missão Guardião · Guardiões em Destaque: o ranking do ciclo (o antigo /rotina-adm/ranking/ leva para cá na web). */
export default function GuardiaoDestaque() {
  const cores = useCores();
  const f = useFiltroGuardiao();
  const { data: d, isPending, isError, error, refetch, isRefetching } = useDestaque(f.pessoa, f.mes);
  // Meses e Guardiões para o filtro (a mesma consulta das outras abas, já em cache na maioria das vezes).
  const { data: g } = useGuardiao(f.pessoa, f.mes);

  return (
    <TelaModulo
      titulo="Guardiões em Destaque"
      subtitulo={g ? `Ciclo de ${g.mes_extenso}` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {d ? (
        <>
          {g ? <FiltroGuardiao guardioes={g.guardioes} pessoa={g.pessoa.id} aoPessoa={f.setPessoa} meses={g.meses} mes={g.mes} aoMes={f.setMes} /> : null}

          <Cartao style={{ padding: 16, gap: 10 }}>
            <Texto variante="corpoForte">Jornada de conquista · {d.pessoa.nome}</Texto>
            <Texto variante="legenda" tom="suave">
              {d.faixas.total_txt} pts · {d.faixas.atual.nome}
              {d.faixas.proxima ? ` · faltam ${d.faixas.falta_txt} para ${d.faixas.proxima.nome}` : ''}
            </Texto>
            <BarraProgresso valor={d.faixas.pct_total} cor={COR_NIVEL[d.faixas.atual.classe] ?? COR_ROTINA} altura={8} />
            {d.minha ? (
              <Texto variante="legenda" tom="fraco">
                {d.minha.posicao}º lugar{d.minha.posicao > 1 ? ` · ${d.minha.atras_do_lider} pts atrás do líder` : ''}
              </Texto>
            ) : null}
          </Cartao>

          {d.linhas.length ? (
            <View className="gap-3">
              <TituloSecao titulo={`Ranking (${d.linhas.length})${d.homologado ? ' · homologado' : ''}`} />
              {d.destaque_minimo ? (
                <Texto variante="legenda" tom="suave">
                  Top 3 do mês: a partir de {d.destaque_minimo} pontos. 1º 300 Confianças + Broche de Destaque, 2º 200, 3º 100.
                </Texto>
              ) : null}
              {d.linhas.map((l) => (
                <LinhaRanking key={l.id} l={l} />
              ))}
            </View>
          ) : (
            <EstadoVazio icone="trophy-outline" titulo="Ninguém no ranking ainda" texto="O ranking mostra quem tem a Rotina ADM liberada e é de loja." />
          )}
          <View className="flex-row flex-wrap justify-center gap-3">
            {d.pilares.map((p) => (
              <View key={p.chave} className="flex-row items-center gap-1">
                <View style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: COR_PILAR[p.chave] }} />
                <Texto variante="legenda" style={{ color: cores.texto3 }}>
                  {p.nome} ({p.maximo})
                </Texto>
              </View>
            ))}
          </View>
        </>
      ) : null}
    </TelaModulo>
  );
}

function LinhaRanking({ l }: { l: LinhaDestaque }) {
  const cores = useCores();
  const medalha = l.elegivel !== false && l.total > 0 && l.posicao <= 3 ? MEDALHA[l.posicao - 1] : null;
  return (
    <Cartao style={{ padding: 14, gap: 8, borderWidth: l.eu ? 2 : 0, borderColor: COR_ROTINA }}>
      <View className="flex-row items-center gap-3">
        <View style={{ width: 32, height: 32, borderRadius: 16, alignItems: 'center', justifyContent: 'center', backgroundColor: medalha ?? cores.superficie2 }}>
          <Texto variante="corpoForte" style={{ color: medalha ? '#FFFFFF' : cores.texto2 }}>
            {String(l.posicao)}
          </Texto>
        </View>
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={1}>
            {l.nome}
            {l.eu ? ' (você)' : ''}
          </Texto>
          <View className="flex-row items-center gap-1">
            <Icone nome={ICONE_NIVEL[l.nivel.classe] ?? 'star-outline'} tamanho={13} cor={COR_NIVEL[l.nivel.classe] ?? COR_ROTINA} />
            <Texto variante="legenda" tom="suave" numberOfLines={1}>
              {l.nivel.nome}
              {l.loja ? ` · ${l.loja}` : ''}
            </Texto>
          </View>
        </View>
        <Texto variante="titulo3">{l.total_txt}</Texto>
      </View>
      {/* Barra de 0 a 100 pontos com os 3 pilares lado a lado (como a web). */}
      <View style={{ flexDirection: 'row', height: 8, borderRadius: 4, overflow: 'hidden', backgroundColor: cores.superficie3 }}>
        {l.pilares.map((p) => (
          <View key={p.chave} style={{ width: `${Math.max(0, Math.min(100, p.w))}%`, backgroundColor: COR_PILAR[p.chave] }} />
        ))}
      </View>
    </Cartao>
  );
}
