import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { AvisoHomologado, AvisoLojaExtra, CartaoAgenda, COR_NIVEL, COR_PILAR, FiltroGuardiao, ICONE_MISSAO, ICONE_NIVEL, irGuardiao, lojaDoRegistro, useFiltroGuardiao } from '@/components/modulos/rotina_adm/guardiao';
import { Atalho, BarraProgresso, COR_ROTINA, COR_TEAL, Faixa, IconeRedondo, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { BotaoIcone, Cartao, Entrada, Icone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useGuardiao } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import { abrirNoPortal } from '@/utils/links';

/** Missão Guardião · Visão geral (/rotina-adm/guardiao/). */
export default function GuardiaoVisao() {
  const cores = useCores();
  const f = useFiltroGuardiao();
  const { data: g, isPending, isError, error, refetch, isRefetching } = useGuardiao(f.pessoa, f.mes, f.loja);
  const corNivel = g ? (COR_NIVEL[g.nivel.classe] ?? COR_ROTINA) : COR_ROTINA;

  return (
    <TelaModulo
      esqueleto="painel"
      titulo="Missão Guardião"
      subtitulo={g ? `${g.proprio ? 'Sua missão' : g.pessoa.nome} · ciclo de ${g.mes_extenso}${g.homologado ? ' · homologado' : !g.aberto ? ' · encerrado' : ''}` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal(`/rotina-adm/guardiao/?${g?.gestor ? `pessoa=${g.pessoa.id}&` : ''}${lojaDoRegistro(g) ? `loja=${lojaDoRegistro(g)}&` : ''}mes=${g?.mes ?? ''}`, 'Missão Guardião')} />}>
      {g ? (
        <>
          <FiltroGuardiao guardioes={g.guardioes} pessoa={g.pessoa.id} aoPessoa={f.setPessoa} lojas={g.lojas} loja={g.loja?.id} aoLoja={f.setLoja} meses={g.meses} mes={g.mes} aoMes={f.setMes} />
          <AvisoLojaExtra g={g} />
          {!g.loja ? <Faixa icone="information-circle-outline" texto="Sem loja no setor principal: as missões da loja não se aplicam." /> : null}
          <AvisoHomologado g={g} />

          <Entrada indice={0}>
            <Cartao style={{ padding: 18, gap: 14 }}>
              <View className="flex-row items-center gap-4">
                <View style={{ width: 92, height: 92, borderRadius: 46, borderWidth: 8, borderColor: corNivel, alignItems: 'center', justifyContent: 'center' }}>
                  <Texto variante="titulo2" style={{ color: corNivel }}>
                    {g.total_txt}
                  </Texto>
                  <Texto variante="legenda" tom="fraco" style={{ fontSize: 11 }}>
                    / 100 pts
                  </Texto>
                </View>
                <View className="flex-1 gap-2">
                  <View className="flex-row items-center gap-2">
                    <Icone nome={ICONE_NIVEL[g.nivel.classe] ?? 'star-outline'} tamanho={18} cor={corNivel} />
                    <Texto variante="corpoForte" style={{ color: corNivel }}>
                      {g.nivel.nome}
                    </Texto>
                  </View>
                  <Texto variante="legenda" tom="suave">
                    {g.faixas.proxima ? `Faltam ${g.faixas.falta_txt} pts para ${g.faixas.proxima.nome}.` : 'Nível máximo do ciclo!'}
                    {g.aberto ? ' Pontos até hoje.' : ''}
                  </Texto>
                  <BarraProgresso valor={g.faixas.pct_na_faixa} cor={corNivel} />
                </View>
              </View>
              <View className="flex-row gap-2">
                {g.faixas.lista.map((x) => (
                  <View key={x.numero} style={{ flex: 1, padding: 8, borderRadius: 10, alignItems: 'center', gap: 2, backgroundColor: x.estado === 'futura' ? cores.superficie2 : `${COR_NIVEL[x.classe] ?? COR_ROTINA}22` }}>
                    <Icone nome={ICONE_NIVEL[x.classe] ?? 'star-outline'} tamanho={16} cor={x.estado === 'futura' ? cores.texto3 : (COR_NIVEL[x.classe] ?? COR_ROTINA)} />
                    <Texto variante="legenda" style={{ fontSize: 10, lineHeight: 13, color: x.estado === 'futura' ? cores.texto3 : cores.texto }} className="text-center">
                      {x.minimo}–{x.ate}
                    </Texto>
                  </View>
                ))}
              </View>
            </Cartao>
          </Entrada>

          <View className="gap-3">
            <TituloSecao titulo="Pilares" />
            {g.pilares.map((p) => (
              <Cartao key={p.chave} onPress={() => irGuardiao('missoes', g)} acessibilidade={`${p.nome}: ${p.pontos_txt} de ${p.maximo}`} style={{ padding: 14, gap: 8 }}>
                <View className="flex-row items-center justify-between">
                  <Texto variante="corpoForte" style={{ color: COR_PILAR[p.chave] }}>
                    {p.nome.toUpperCase()}
                  </Texto>
                  <Texto variante="corpoForte">
                    {p.pontos_txt}
                    <Texto variante="legenda" tom="suave">
                      /{p.maximo}
                    </Texto>
                  </Texto>
                </View>
                <BarraProgresso valor={p.pct} cor={COR_PILAR[p.chave]} />
                <Texto variante="legenda" tom="suave">
                  {p.lema}
                </Texto>
                <View className="flex-row flex-wrap gap-2">
                  {p.missoes.map((m) => (
                    <View key={m.chave} className="flex-row items-center gap-1">
                      <Icone nome={ICONE_MISSAO[m.chave] ?? 'ellipse-outline'} tamanho={14} cor={m.status === 'cumprida' ? estado.sucesso : cores.texto3} />
                      <Texto variante="legenda" tom="fraco">
                        {m.pontos_txt}/{m.maximo}
                      </Texto>
                    </View>
                  ))}
                </View>
              </Cartao>
            ))}
          </View>

          {g.atrasadas.length ? (
            <View className="gap-2">
              <TituloSecao titulo={`Atrasadas (${g.atrasadas.length})`} />
              {g.atrasadas.map((c, i) => (
                <CartaoAgenda key={`a${i}`} c={c} g={g} />
              ))}
            </View>
          ) : null}
          {g.proximas.length ? (
            <View className="gap-2">
              <TituloSecao titulo="Próximas missões" />
              {g.proximas.map((c, i) => (
                <CartaoAgenda key={`p${i}`} c={c} g={g} />
              ))}
            </View>
          ) : null}

          <View className="gap-3">
            <TituloSecao titulo="Abas" />
            <Atalho icone="checkmark-done-outline" titulo="Minhas missões" detalhe={`As ${g.pilares.reduce((n, p) => n + p.missoes.length, 0)} missões com o detalhe e os registros`} onPress={() => irGuardiao('missoes', g)} />
            <Atalho icone="shield-outline" titulo="Proteção LVUT" detalhe="Contagens por janela e Recuperação" cor={COR_TEAL} onPress={() => irGuardiao('lvut', g)} />
            <Atalho icone="calendar-outline" titulo="Agenda de Missões" detalhe={`${g.abertas} em aberto · ${g.concluidas} cumprida(s)`} cor={estado.info} onPress={() => irGuardiao('agenda', g)} />
            <Atalho icone="trophy-outline" titulo="Guardiões em Destaque" detalhe={g.regras_novas ? 'Ranking, Top 3, jornada do ciclo e fechamento do mês' : 'O ranking do ciclo'} cor="#F59E0B" onPress={() => irGuardiao('destaque', g)} />
            <Atalho
              icone="cube-outline"
              titulo="Gestão de Mercadorias"
              detalhe="Entrega por consultor e divergências com o SAP × Vivo GO"
              cor={estado.perigo}
              onPress={() => router.push({ pathname: '/modulo/rotina_adm/guardiao/chips', params: (g.gestor || lojaDoRegistro(g)) && g.loja ? { loja: String(g.loja.id) } : {} } as unknown as Href)}
            />
          </View>
          <View className="flex-row items-center justify-center gap-2">
            <IconeRedondo icone="shield-checkmark-outline" cor={COR_ROTINA} tamanho={28} />
            <Texto variante="legenda" tom="fraco">
              Faltam {g.faltam_txt} pts para os 100 do ciclo.
            </Texto>
          </View>
        </>
      ) : null}
    </TelaModulo>
  );
}
