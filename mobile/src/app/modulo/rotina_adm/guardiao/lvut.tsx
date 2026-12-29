import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { CartaoCategoria, useComecarContagem } from '@/components/modulos/rotina_adm/central';
import { AvisoLojaExtra, FiltroGuardiao, lojaDoRegistro, useFiltroGuardiao } from '@/components/modulos/rotina_adm/guardiao';
import { avisarErro, avisarOk, COR_TEAL, dataCurta, EstadoVazioLoja, Folha, ICONE_CATEGORIA, ir, Mini, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Botao, Campo, Cartao, Icone, type NomeIcone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useGuardiao, useRegularizar } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import type { ContagemEstoque, SituacaoJanela } from '@/services/modulos/rotina_adm';

const VISUAL: Record<SituacaoJanela, { cor: string; icone: NomeIcone }> = {
  conquistada: { cor: estado.sucesso, icone: 'checkmark-circle' },
  recuperada: { cor: COR_TEAL, icone: 'sync-circle' },
  bloqueada: { cor: estado.alerta, icone: 'lock-closed' },
  pendente: { cor: '#6B7280', icone: 'hourglass-outline' },
  perdida: { cor: estado.perigo, icone: 'close-circle' },
  nao_realizada: { cor: estado.perigo, icone: 'close-circle-outline' },
};

/** Missão Guardião · Proteção LVUT: as 16 contagens do mês (4 categorias × 4 janelas) e o Protocolo de Recuperação. */
export default function GuardiaoLvut() {
  const cores = useCores();
  const f = useFiltroGuardiao();
  const { data: g, isPending, isError, error, refetch, isRefetching } = useGuardiao(f.pessoa, f.mes, f.loja);
  const { comecar, iniciando, categoriaIniciando } = useComecarContagem(g?.loja?.id ?? null);
  const regularizar = useRegularizar();
  const [alvo, setAlvo] = useState<ContagemEstoque | null>(null);
  const [texto, setTexto] = useState('');
  const missoes = g?.pilares.flatMap((p) => p.missoes) ?? [];
  const m = missoes.find((x) => x.chave === 'lvut');
  const r = missoes.find((x) => x.chave === 'recuperacao');

  return (
    <TelaModulo
      titulo="Proteção LVUT"
      subtitulo={g ? `${g.loja?.nome ?? 'Sem loja'} · ciclo de ${g.mes_extenso}` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {g ? (
        <>
          <FiltroGuardiao guardioes={g.guardioes} pessoa={g.pessoa.id} aoPessoa={f.setPessoa} lojas={g.lojas} loja={g.loja?.id} aoLoja={f.setLoja} meses={g.meses} mes={g.mes} aoMes={f.setMes} />
          <AvisoLojaExtra g={g} />
          {!g.loja || !m ? (
            <EstadoVazioLoja />
          ) : (
            <>
              <Cartao style={{ padding: 16, gap: 12 }}>
                <View className="flex-row items-center justify-between gap-2">
                  <Texto variante="corpoForte" className="flex-1">
                    Central de Proteção · Missão 05 — {m.nome}
                  </Texto>
                  <Texto variante="titulo2" style={{ color: COR_TEAL }}>
                    {m.pontos_txt}/{m.maximo}
                  </Texto>
                </View>
                <Mini
                  itens={[
                    { rotulo: 'conquistadas', valor: m.conquistadas ?? 0, cor: estado.sucesso },
                    { rotulo: 'bloqueadas', valor: m.bloqueadas ?? 0, cor: m.bloqueadas ? estado.alerta : undefined },
                    { rotulo: 'pendentes', valor: m.pendentes ?? 0 },
                    { rotulo: 'perdidas', valor: m.perdidas ?? 0, cor: m.perdidas ? estado.perigo : undefined },
                  ]}
                />
                <Texto variante="legenda" tom="suave">
                  Cada categoria é contada uma vez em cada janela do mês ({(m.janelas ?? []).map((j) => `${dataCurta(j.de).slice(0, 2)}–${dataCurta(j.ate)}`).join(', ')}) e vale {g.por_contagem} {g.por_contagem === '1,25' ? 'ponto' : 'pontos'}. {m.aviso ? `${m.aviso} ` : ''}Contagem com divergência
                  fica bloqueada até a regularização.
                  {g.regras_novas ? ' A validar: a abrangência da EXPO ainda será definida por Operações; por enquanto a contagem cobre o depósito LVUT.' : ''}
                </Texto>
              </Cartao>

              {g.pode_marcar && g.mes_atual ? (
                <View className="gap-3">
                  <TituloSecao titulo="Registrar contagem de hoje" />
                  <Texto variante="legenda" tom="suave">
                    A lista do que contar vem do SAP (depósito LVUT da loja, última carga). Bipe o serial/IMEI de cada unidade; cada bip fica salvo na hora.
                  </Texto>
                  {g.estoque_semana.map((c) => (
                    <CartaoCategoria
                      key={c.chave}
                      c={c}
                      podeMarcar={g.pode_marcar}
                      iniciando={iniciando && categoriaIniciando === c.chave}
                      aoComecar={() => comecar(c.chave, c.nome, g.loja?.nome)}
                    />
                  ))}
                </View>
              ) : null}

              <View className="gap-3">
                <TituloSecao titulo="Contagens por janela" />
                {(m.grade ?? []).map((cat) => (
                  <Cartao key={cat.chave} style={{ padding: 14, gap: 10 }}>
                    <View className="flex-row items-center gap-2">
                      <Icone nome={ICONE_CATEGORIA[cat.chave]} tamanho={18} cor={cores.texto2} />
                      <Texto variante="corpoForte" className="flex-1">
                        {cat.nome}
                      </Texto>
                      <Texto variante="legenda" tom="suave">
                        {cat.pontos}/5
                      </Texto>
                    </View>
                    <View className="flex-row gap-2">
                      {cat.celulas.map((x) => {
                        const v = VISUAL[x.situacao];
                        return (
                          <View
                            key={x.janela}
                            accessible
                            accessibilityLabel={`Janela ${x.janela}: ${x.situacao_nome}`}
                            style={{ flex: 1, alignItems: 'center', gap: 4, paddingVertical: 8, borderRadius: 10, backgroundColor: `${v.cor}1A`, borderWidth: x.atual ? 2 : 0, borderColor: v.cor }}>
                            <Texto variante="legenda" style={{ fontSize: 10, lineHeight: 12, color: cores.texto2 }}>
                              {dataCurta(x.de).slice(0, 2)}–{dataCurta(x.ate)}
                            </Texto>
                            <Icone nome={v.icone} tamanho={18} cor={v.cor} />
                            <Texto variante="legenda" style={{ fontSize: 9, lineHeight: 11, color: v.cor }} className="text-center" numberOfLines={2}>
                              {x.situacao_nome}
                            </Texto>
                          </View>
                        );
                      })}
                    </View>
                  </Cartao>
                ))}
              </View>

              {r ? (
                <View className="gap-3">
                  <TituloSecao
                    titulo={g.regras_novas ? r.nome : 'Protocolo de Recuperação LVUT'}
                    direita={
                      <Texto variante="corpoForte" style={{ color: COR_TEAL }}>
                        {r.pontos_txt}/10
                      </Texto>
                    }
                  />
                  <Texto variante="legenda" tom="suave">
                    {r.resumo}{' '}
                    {g.regras_novas
                      ? 'Os 10 pontos são proporcionais às divergências regularizadas até o fim do mês; sem divergência, a pontuação é integral.'
                      : 'A missão começa com os 10 pontos e desconta as divergências em aberto na proporção do que foi contado no mês; regularizar devolve os pontos.'}
                  </Texto>
                  {(r.abertas ?? []).map((c) => (
                    <Cartao key={c.id} style={{ padding: 14, gap: 8 }}>
                      <View className="flex-row items-center gap-2">
                        <Texto variante="corpoForte" className="flex-1">
                          {c.categoria_nome} · contada em {dataCurta(c.data)}
                          {c.itens ? ` · ${c.itens} item(ns)` : ''}
                        </Texto>
                        <Selo texto={`${c.divergencias} divergência(s)`} cor={estado.perigo} />
                      </View>
                      {c.feito_por ? (
                        <Texto variante="legenda" tom="suave">
                          por {c.feito_por}
                        </Texto>
                      ) : null}
                      {c.observacao ? (
                        <Texto variante="legenda" tom="suave">
                          “{c.observacao}”
                        </Texto>
                      ) : null}
                      {g.pode_marcar ? (
                        <Botao
                          titulo="Regularizar"
                          icone="lock-open-outline"
                          tamanho="sm"
                          onPress={() => {
                            setAlvo(c);
                            setTexto('');
                          }}
                        />
                      ) : null}
                    </Cartao>
                  ))}
                  <Botao titulo="Centro de Recuperação LVUT (item a item)" icone="sync-outline" variante="secundario" onPress={() => ir('/modulo/rotina_adm/recuperacao', { loja: g.loja?.id })} />
                </View>
              ) : null}
            </>
          )}
        </>
      ) : null}

      <Folha aberta={!!alvo} titulo={alvo ? `Regularizar · ${alvo.categoria_nome} (${dataCurta(alvo.data)})` : ''} aoFechar={() => setAlvo(null)}>
        <Campo value={texto} onChangeText={setTexto} rotulo="O que foi feito (evidência)" placeholder="Ex.: ajuste no SAP, nota de transferência, produto localizado" maxLength={2000} multiline />
        <Botao
          titulo="Regularizar"
          icone="lock-open-outline"
          desativado={!texto.trim()}
          carregando={regularizar.isPending}
          onPress={() =>
            alvo &&
            regularizar.mutate(
              { id: alvo.id, pessoa: g?.gestor ? g.pessoa.id : undefined, mes: g?.mes, loja: lojaDoRegistro(g), regularizacao: texto },
              {
                onSuccess: (x) => {
                  setAlvo(null);
                  avisarOk(x.mensagem);
                },
                onError: (e) => avisarErro(e),
              },
            )
          }
        />
      </Folha>
    </TelaModulo>
  );
}
