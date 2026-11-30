import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Leitor } from '@/components/modulos/rotina_adm/leitor';
import { avisarErro, avisarOk, COR_TEAL, dataCurta, Escolhas, Folha, Mini, numero, plural, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Botao, Campo, Cartao, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useRecuperacao, useResolver } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import type { ContagemEstoque, Divergencia } from '@/services/modulos/rotina_adm';

/** Centro de Recuperação LVUT: trata item a item o que faltou ou sobrou na contagem (a própria view da web). */
export default function CentroDeRecuperacao() {
  const cores = useCores();
  const loja = numero(useLocalSearchParams<{ loja?: string }>().loja);
  const { data: d, isPending, isError, error, refetch, isRefetching } = useRecuperacao(loja);
  const resolver = useResolver(loja);
  const [item, setItem] = useState<Divergencia | null>(null);
  const [resolucao, setResolucao] = useState('');
  const [obs, setObs] = useState('');
  const [antiga, setAntiga] = useState<ContagemEstoque | null>(null);
  const [regularizacao, setRegularizacao] = useState('');

  function enviar(campos: Parameters<typeof resolver.mutate>[0], depois: () => void) {
    resolver.mutate(
      { loja: d?.loja.id, ...campos },
      {
        onSuccess: (r) => {
          depois();
          avisarOk(r.mensagem);
        },
        onError: (e) => avisarErro(e),
      },
    );
  }

  return (
    <TelaModulo
      titulo="Centro de Recuperação LVUT"
      subtitulo={d ? `${d.loja.nome} · trate cada item até o fim do ciclo para recuperar os pontos` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {d ? (
        <>
          <Cartao style={{ padding: 16, gap: 12 }}>
            {d.protocolo ? (
              <View className="flex-row items-center justify-between gap-3">
                <Texto variante="corpoForte" className="flex-1">
                  Protocolo de Recuperação
                </Texto>
                <Texto variante="titulo2" style={{ color: COR_TEAL }}>
                  {d.protocolo.pontos_txt}
                  <Texto variante="legenda" tom="suave">
                    /{d.protocolo.maximo}
                  </Texto>
                </Texto>
              </View>
            ) : null}
            <Mini
              itens={[
                { rotulo: 'em aberto', valor: d.aberto, cor: d.aberto ? estado.perigo : undefined },
                { rotulo: 'faltando (no SAP, não achado)', valor: d.faltando, cor: d.faltando ? estado.alerta : undefined },
                { rotulo: 'sobrando (fora do SAP)', valor: d.sobrando, cor: d.sobrando ? estado.info : undefined },
                { rotulo: 'resolvidos', valor: d.resolvidos },
              ]}
            />
            {d.protocolo ? (
              <Texto variante="legenda" tom="suave">
                {d.protocolo.resumo}
              </Texto>
            ) : null}
          </Cartao>

          {d.pode_marcar && d.faltando ? (
            <Cartao style={{ padding: 16, gap: 12 }}>
              <Texto variante="corpoForte">Achou um item que faltava?</Texto>
              <Leitor
                cameraAberta={false}
                rotuloBotao="Localizado"
                placeholder="Serial/IMEI do item localizado"
                desativado={resolver.isPending}
                aoLer={(codigo) => enviar({ acao: 'localizar', codigo }, () => undefined)}
              />
            </Cartao>
          ) : null}

          {d.contagens.length ? (
            d.contagens.map((r) => {
              const c = r.contagem;
              return (
                <View key={c.id} className="gap-2">
                  <TituloSecao
                    titulo={`${c.categoria_nome} · ${dataCurta(c.data)}${c.feito_por_curto ? ` · ${c.feito_por_curto}` : ''}`}
                    direita={<Selo texto={r.por_item ? `${r.abertos.length} de ${c.divergencias} em aberto` : plural(c.divergencias, 'divergência', 'divergências')} cor={estado.perigo} />}
                  />
                  {r.por_item ? (
                    <Cartao style={{ paddingVertical: 4 }}>
                      {r.abertos.map((i, n) => (
                        <View key={i.id} className="flex-row items-center gap-3" style={{ paddingHorizontal: 14, paddingVertical: 10, borderTopWidth: n ? 1 : 0, borderTopColor: cores.bordaSuave }}>
                          <Selo texto={i.tipo === 'FALTA' ? 'Faltando' : 'Sobrando'} cor={i.tipo === 'FALTA' ? estado.alerta : estado.info} />
                          <View className="flex-1 gap-0.5">
                            <Texto variante="corpoForte" numberOfLines={2}>
                              {i.nome || 'Fora do SAP'}
                            </Texto>
                            <Texto variante="legenda" tom="suave" selectable>
                              {i.codigo}
                              {i.com_serial ? '' : ' · sem serial'}
                            </Texto>
                          </View>
                          {d.pode_marcar ? (
                            <Botao
                              titulo="Resolver"
                              tamanho="sm"
                              variante="secundario"
                              onPress={() => {
                                setItem(i);
                                setResolucao('');
                                setObs('');
                              }}
                            />
                          ) : null}
                        </View>
                      ))}
                      {r.resolvidos.length ? (
                        <Texto variante="legenda" tom="sucesso" style={{ padding: 14 }}>
                          {r.resolvidos.length} já resolvido(s):{' '}
                          {r.resolvidos
                            .slice(0, 6)
                            .map((i) => `${i.nome || i.codigo} (${i.resolucao_nome.toLowerCase()})`)
                            .join(', ')}
                          {r.resolvidos.length > 6 ? '…' : ''}
                        </Texto>
                      ) : null}
                    </Cartao>
                  ) : (
                    <Cartao style={{ padding: 14, gap: 10 }}>
                      {c.observacao ? (
                        <Texto variante="legenda" tom="suave">
                          “{c.observacao}”
                        </Texto>
                      ) : null}
                      {d.pode_marcar ? (
                        <Botao
                          titulo="Regularizar"
                          icone="lock-open-outline"
                          onPress={() => {
                            setAntiga(c);
                            setRegularizacao('');
                          }}
                        />
                      ) : null}
                    </Cartao>
                  )}
                </View>
              );
            })
          ) : (
            <EstadoVazio icone="shield-checkmark-outline" titulo="Nenhuma divergência em aberto" texto="Tudo que foi contado bateu ou já foi recuperado." />
          )}
        </>
      ) : null}

      <Folha aberta={!!item} titulo={item ? `${item.tipo === 'FALTA' ? 'Faltando' : 'Sobrando'} · ${item.nome || item.codigo}` : ''} aoFechar={() => setItem(null)}>
        <Texto variante="legenda" tom="suave">
          O que foi feito?
        </Texto>
        <Escolhas opcoes={(d?.resolucoes ?? []).filter((o) => o.valor !== 'LOCALIZADO' || item?.tipo === 'FALTA')} valor={resolucao} aoMudar={setResolucao} />
        <Campo value={obs} onChangeText={setObs} placeholder="Evidência (ex.: nº do ajuste, nota)" maxLength={2000} rotulo="Evidência" multiline />
        <Botao
          titulo="Resolver"
          icone="checkmark"
          desativado={!resolucao}
          carregando={resolver.isPending}
          onPress={() => item && enviar({ divergencia: item.id, resolucao, observacao: obs }, () => setItem(null))}
        />
      </Folha>

      <Folha aberta={!!antiga} titulo={antiga ? `Regularizar · ${antiga.categoria_nome} (${dataCurta(antiga.data)})` : ''} aoFechar={() => setAntiga(null)}>
        <Campo value={regularizacao} onChangeText={setRegularizacao} placeholder="Ex.: ajuste no SAP, produto localizado" maxLength={2000} rotulo="O que foi feito (evidência)" multiline />
        <Botao
          titulo="Regularizar"
          icone="lock-open-outline"
          desativado={!regularizacao.trim()}
          carregando={resolver.isPending}
          onPress={() => antiga && enviar({ acao: 'contagem', contagem: antiga.id, regularizacao }, () => setAntiga(null))}
        />
      </Folha>
    </TelaModulo>
  );
}
