import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { COR_NIVEL, COR_PILAR, FiltroGuardiao, ICONE_NIVEL, useFiltroGuardiao } from '@/components/modulos/rotina_adm/guardiao';
import { avisarErro, avisarOk, BarraProgresso, COR_ROTINA, COR_TEAL, dataCurta, dataHoraCurta, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Botao, Cartao, EstadoVazio, Icone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useDestaque, useFechamentoGuardiao, useGuardiao } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import type { Destaque, Guardiao, LinhaDestaque } from '@/services/modulos/rotina_adm';

const MEDALHA = ['#F5B301', '#9CA3AF', '#C2763A'];

/**
 * Missão Guardião · Guardiões em Destaque (templates/rotina_adm/guardiao/destaque.html): o ranking do mês; do Ciclo 1
 * (dez/2026) em diante, o Top 3 a partir de 85 pontos com os prêmios, a jornada do ciclo com a bonificação e, para
 * quem gere, o fechamento (DP valida → Operações homologa; só o SUPERADMIN reabre).
 */
export default function GuardiaoDestaque() {
  const cores = useCores();
  const f = useFiltroGuardiao();
  const { data: d, isPending, isError, error, refetch, isRefetching } = useDestaque(f.pessoa, f.mes);
  // Meses e Guardiões para o filtro (a mesma consulta das outras abas, já em cache na maioria das vezes).
  const { data: g } = useGuardiao(f.pessoa, f.mes);
  const novo = !!d?.regras_novas;
  const demais = d ? (novo && d.podio.length ? d.linhas.filter((l) => !d.podio.some((p) => p.id === l.id)) : d.linhas) : [];

  return (
    <TelaModulo
      titulo="Guardiões em Destaque"
      subtitulo={g ? `Ciclo de ${g.mes_extenso}${d?.homologado ? ' · homologado' : ''}` : undefined}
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

          {novo ? <Top3 d={d} /> : null}
          {novo && d.jornada ? <Jornada d={d} /> : null}
          {novo && d.fechamento && g ? <Fechamento d={d} g={g} /> : null}

          {d.linhas.length ? (
            <View className="gap-3">
              <TituloSecao titulo={`${novo && d.podio.length ? 'Demais Guardiões' : 'Ranking'} (${demais.length})${d.homologado ? ' · homologado' : ''}`} />
              {demais.map((l) => (
                <LinhaRanking key={l.id} l={l} medalhas={!novo} />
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
          <Texto variante="legenda" tom="fraco">
            {novo
              ? 'Desempate: maior percentual de aprovação nas fotos do estoque; se o empate continuar, ordem alfabética. O reconhecimento do mês não depende da bonificação do ciclo.'
              : 'Neste mês o desempate era por ordem alfabética.'}
          </Texto>
        </>
      ) : null}
    </TelaModulo>
  );
}

/** O Top 3 do mês (Conexão ADM): só quem tem o mínimo de pontos, com o prêmio de cada lugar. */
function Top3({ d }: { d: Destaque }) {
  return (
    <View className="gap-3">
      <TituloSecao titulo="Top 3 do mês" />
      {d.podio.length ? (
        d.podio.map((l) => <LinhaRanking key={l.id} l={l} medalhas />)
      ) : (
        <Texto variante="legenda" tom="suave">
          {d.aberto
            ? `Ainda ninguém chegou aos ${d.destaque_minimo ?? 85} pontos deste mês, o mínimo para o Top 3.`
            : `Ninguém chegou aos ${d.destaque_minimo ?? 85} pontos: sem reconhecimento neste mês.`}
        </Texto>
      )}
      <Texto variante="legenda" tom="suave">
        {d.homologado_em
          ? `Top 3 homologado em ${dataCurta(d.homologado_em)}: participam do Conexão ADM, no escritório.`
          : 'Os três elegíveis mais bem classificados no fechamento participam do Conexão ADM, no escritório.'}
      </Texto>
      {d.premios?.length ? (
        <Cartao style={{ padding: 12, gap: 6 }}>
          {d.premios.map((p, i) => (
            <View key={i} className="flex-row items-center gap-2">
              <View style={{ width: 22, height: 22, borderRadius: 11, alignItems: 'center', justifyContent: 'center', backgroundColor: MEDALHA[i] }}>
                <Texto variante="legenda" style={{ color: '#FFFFFF', fontSize: 11 }}>
                  {`${i + 1}º`}
                </Texto>
              </View>
              <Texto variante="legenda">
                {p.confiancas} Confianças{p.extra ? ` + ${p.extra}` : ''}
              </Texto>
            </View>
          ))}
          <Texto variante="legenda" tom="fraco">
            A partir de {d.destaque_minimo ?? 85} pontos. As Confianças não são creditadas sozinhas.
          </Texto>
        </Cartao>
      ) : null}
    </View>
  );
}

/** Os meses do ciclo de bonificação, a média e a bonificação de cada nível (só mostra: o portal não paga). */
function Jornada({ d }: { d: Destaque }) {
  const cores = useCores();
  const j = d.jornada!;
  return (
    <Cartao style={{ padding: 16, gap: 10 }}>
      <View className="flex-row items-center gap-2">
        <Icone nome="git-network-outline" tamanho={18} cor={COR_ROTINA} />
        <Texto variante="corpoForte" className="flex-1">
          Ciclo {j.numero} · {d.proprio ? 'sua jornada' : `jornada de ${d.pessoa.nome}`}
        </Texto>
      </View>
      <View className="flex-row gap-2">
        {j.meses.map((m) => (
          <View
            key={m.mes}
            className="flex-1 items-center gap-0.5"
            style={{ paddingVertical: 8, borderRadius: 10, borderWidth: m.foco ? 2 : 1, borderColor: m.foco ? COR_ROTINA : cores.borda, opacity: m.futuro ? 0.55 : 1 }}>
            <Texto variante="legenda" tom="suave" style={{ fontSize: 11 }}>
              {m.nome.slice(0, 3)} {String(m.ano).slice(2)}
            </Texto>
            <Texto variante="corpoForte">{m.total_txt || '—'}</Texto>
            <Texto variante="legenda" tom="fraco" style={{ fontSize: 10 }}>
              {m.homologado ? 'Homologado' : m.futuro ? 'A seguir' : m.atual ? 'Até hoje' : 'A homologar'}
            </Texto>
          </View>
        ))}
      </View>
      {j.nivel ? (
        <Texto variante="legenda" tom="suave">
          Média {j.parcial ? 'até aqui' : 'do ciclo'}: {j.media_txt} pts · {j.nivel.nome}
        </Texto>
      ) : null}
      {(d.bonificacao ?? []).map((b) => {
        const atual = j.nivel?.classe === b.classe;
        const cor = COR_NIVEL[b.classe] ?? COR_ROTINA;
        return (
          <View key={b.classe} className="flex-row items-center gap-2" style={{ padding: 8, borderRadius: 8, borderWidth: atual ? 2 : 1, borderColor: atual ? cor : cores.borda }}>
            <Icone nome={ICONE_NIVEL[b.classe] ?? 'star-outline'} tamanho={16} cor={cor} />
            <Texto variante="legenda" className="flex-1">
              {b.nome}
            </Texto>
            <Texto variante="legenda" style={{ color: cor }}>
              {b.texto}
            </Texto>
          </View>
        );
      })}
      <Texto variante="legenda" tom="fraco">
        A bonificação é do ciclo inteiro. A Missão de Excelência exige 100 pontos em todos os meses.
      </Texto>
    </Cartao>
  );
}

/** Fechamento do mês para quem gere: DP valida a assiduidade, Operações avalia as fotos e homologa; SUPERADMIN reabre. */
function Fechamento({ d, g }: { d: Destaque; g: Guardiao }) {
  const f = d.fechamento!;
  const fechar = useFechamentoGuardiao();
  const fotosOk = !f.fotos_sem_avaliacao && !f.aberto;

  function rodar(acao: 'validar_dp' | 'homologar' | 'reabrir') {
    fechar.mutate(
      { acao, pessoa: g.gestor ? g.pessoa.id : undefined, mes: d.mes },
      { onSuccess: (r) => avisarOk(r.mensagem), onError: (e) => avisarErro(e) },
    );
  }

  function confirmar(acao: 'homologar' | 'reabrir') {
    const texto =
      acao === 'homologar'
        ? `Homologar ${g.mes_extenso}? O ranking fica guardado como está agora.`
        : `Reabrir ${g.mes_extenso}? O ranking guardado e a validação do DP são apagados.`;
    Alert.alert(acao === 'homologar' ? 'Homologar o mês' : 'Reabrir o mês', texto, [
      { text: 'Cancelar', style: 'cancel' },
      { text: acao === 'homologar' ? 'Homologar' : 'Reabrir', style: acao === 'reabrir' ? 'destructive' : 'default', onPress: () => rodar(acao) },
    ]);
  }

  return (
    <Cartao style={{ padding: 16, gap: 10 }}>
      <View className="flex-row items-center gap-2">
        <Icone nome="clipboard-outline" tamanho={18} cor={COR_TEAL} />
        <Texto variante="corpoForte" className="flex-1">
          Fechamento de {g.mes_extenso}
        </Texto>
      </View>
      <Passo
        feito={!!f.dp_validado_em}
        titulo="DP valida a assiduidade"
        texto={f.dp_validado_em ? `${dataHoraCurta(f.dp_validado_em)} · ${f.dp_validado_por ?? '—'}` : 'Registre depois que o DP conferir faltas, atrasos e abonos do mês.'}
      />
      <Passo
        feito={fotosOk}
        titulo="Operações avalia as fotos"
        texto={f.fotos_sem_avaliacao ? `${f.fotos_sem_avaliacao} foto(s) aguardando avaliação, em Minhas missões.` : 'Nenhuma foto aguardando avaliação.'}
      />
      <Passo
        feito={!!f.homologado_em}
        titulo="Operações homologa a pontuação e o ranking"
        texto={f.homologado_em ? `${dataHoraCurta(f.homologado_em)} · ${f.homologado_por ?? '—'}` : 'Guarda o ranking do mês: depois disso os pontos não mudam.'}
      />
      {f.pode_fechar ? (
        <View className="flex-row flex-wrap gap-2">
          {!f.dp_validado_em ? (
            <Botao titulo="DP validou a assiduidade" icone="person-circle-outline" tamanho="sm" carregando={fechar.isPending} onPress={() => rodar('validar_dp')} />
          ) : !f.homologado_em ? (
            <Botao titulo="Homologar o mês" icone="lock-closed-outline" tamanho="sm" desativado={!!f.fotos_sem_avaliacao} carregando={fechar.isPending} onPress={() => confirmar('homologar')} />
          ) : null}
          {d.superadmin && f.existe ? <Botao titulo="Reabrir" icone="arrow-undo-outline" tamanho="sm" variante="secundario" desativado={fechar.isPending} onPress={() => confirmar('reabrir')} /> : null}
        </View>
      ) : (
        <Texto variante="legenda" tom="fraco">
          O fechamento abre no dia 1º do mês seguinte.
        </Texto>
      )}
    </Cartao>
  );
}

function Passo({ feito, titulo, texto }: { feito: boolean; titulo: string; texto: string }) {
  const cores = useCores();
  return (
    <View className="flex-row items-start gap-2">
      <Icone nome={feito ? 'checkmark-circle' : 'ellipse-outline'} tamanho={18} cor={feito ? estado.sucesso : cores.texto3} />
      <View className="flex-1 gap-0.5">
        <Texto variante="legenda" style={{ fontWeight: '600' }}>
          {titulo}
        </Texto>
        <Texto variante="legenda" tom="suave">
          {texto}
        </Texto>
      </View>
    </View>
  );
}

function LinhaRanking({ l, medalhas }: { l: LinhaDestaque; medalhas: boolean }) {
  const cores = useCores();
  const medalha = medalhas && l.elegivel !== false && l.total > 0 && l.posicao <= 3 ? MEDALHA[l.posicao - 1] : null;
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
              {l.premio ? `${l.premio.confiancas} Confianças${l.premio.extra ? ` + ${l.premio.extra}` : ''}` : l.nivel.nome}
              {l.loja ? ` · ${l.loja}` : ''}
            </Texto>
          </View>
          {l.aprovacao_txt ? (
            <Texto variante="legenda" tom="fraco" numberOfLines={1}>
              {l.aprovacao_txt}% das fotos do estoque aprovadas
            </Texto>
          ) : null}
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
