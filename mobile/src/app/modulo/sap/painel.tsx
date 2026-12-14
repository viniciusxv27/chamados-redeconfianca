/** Painel da auditoria (a /sap/painel/ da web): o que está aberto, o que foi tratado e se o tratamento pegou. */
import { router } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { FiltrosAuditoria, RodapeAuditoria } from '@/components/modulos/sap/filtros';
import { AvisoSap, AZUL_SAP, Barra, CartaoLinha, Secao } from '@/components/modulos/sap/pecas';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Botao, Cartao, Chip, Pressionavel, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAtualizarSap, usePainelSap } from '@/hooks/modulos/sap';
import { mensagemDoErro } from '@/services/api';
import type { FiltroAuditoria, LinhaSap } from '@/services/modulos/sap';
import { numero, porcentagem, reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

const PRIMEIROS = 5;

/** Listas longas abrem com as primeiras; o resto vem no toque. */
function ListaCurta({ itens, vazio }: { itens: LinhaSap[]; vazio: string }) {
  const [tudo, setTudo] = useState(false);
  if (!itens.length) {
    return (
      <Texto variante="legenda" tom="fraco">
        {vazio}
      </Texto>
    );
  }
  return (
    <View style={{ gap: 10 }}>
      {(tudo ? itens : itens.slice(0, PRIMEIROS)).map((l) => (
        <CartaoLinha key={l.id} l={l} />
      ))}
      {!tudo && itens.length > PRIMEIROS ? <Botao titulo={`Ver mais ${itens.length - PRIMEIROS}`} variante="fantasma" tamanho="sm" onPress={() => setTudo(true)} /> : null}
    </View>
  );
}

export default function PainelDaAuditoria() {
  const [filtro, setFiltro] = useState<FiltroAuditoria>({});
  const { texto, setTexto, busca } = useBuscaAdiada();
  const completo = useMemo(() => ({ ...filtro, q: busca || undefined }), [filtro, busca]);
  const q = usePainelSap(completo);
  const atualizar = useAtualizarSap();
  const d = q.data;

  /** Abre a lista com o recorte do painel mais o que foi tocado. */
  const verNaLista = (extra: FiltroAuditoria) => {
    const params = Object.fromEntries(Object.entries({ grupo: 'todos', mes: d?.filtros.mes, ...completo, ...extra }).filter(([, v]) => v));
    router.push({ pathname: '/modulo/sap/auditoria' as never, params: params as Record<string, string> });
  };
  const n = d?.numeros;
  const maiorLoja = Math.max(1, ...(d?.por_loja ?? []).map((l) => l.total));
  const maiorTipo = Math.max(1, ...(d?.por_tipo ?? []).map((t) => t.abertas + t.tratadas));
  const maiorIdade = Math.max(1, ...(d?.idade ?? []).map((i) => i.n));
  const maiorRitmo = Math.max(1, ...(d?.ritmo ?? []).map((r) => r.n));

  return (
    <TelaModulo titulo="Painel" subtitulo="Auditoria SAP" esqueleto="painel" carregando={q.isPending} erro={q.isError && !d ? q.error : undefined} aoAtualizar={() => void q.refetch()} atualizando={q.isRefetching}>
      {d && n ? (
        <>
          {d.leitura_atrasada ? (
            <View style={{ gap: 8 }}>
              <AvisoSap texto={`A última leitura do SAP foi em ${dataHora(d.ultima_ok)}. O que foi marcado depois disso fica aguardando até o SAP ser lido de novo.`} />
              {d.e_gestor ? (
                <Botao
                  titulo={atualizar.isPending ? 'Lendo o SAP (~30 s)…' : 'Ler o SAP agora'}
                  icone="refresh"
                  variante="secundario"
                  tamanho="sm"
                  carregando={atualizar.isPending}
                  onPress={() => atualizar.mutate(undefined, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })}
                />
              ) : null}
            </View>
          ) : null}

          <FiltrosAuditoria filtro={filtro} aoMudar={setFiltro} escolhas={d} texto={texto} aoDigitar={setTexto} painel />

          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Pendências abertas" valor={numero(n.abertas)} detalhe={`${reais(n.valor_aberto)} de diferença`} icone="alert-circle-outline" cor={estado.alerta} />
            <Indicador rotulo="Tratado" valor={porcentagem(n.percentual, false)} detalhe={`${numero(n.total)} linha(s) na auditoria`} icone="checkmark-done-outline" cor={AZUL_SAP} />
            <Indicador rotulo="Resolvidas, aguardando leitura" valor={numero(n.aguardando)} icone="time-outline" cor={estado.info} />
            <Indicador rotulo="Resolvidas, mas ainda pendentes" valor={numero(n.pendentes)} icone="refresh-circle-outline" cor={estado.perigo} />
            <Indicador rotulo="Corrigidas (saíram do SAP)" valor={numero(n.corrigidas)} detalhe={`${numero(n.corrigidas_marcadas)} marcada(s) antes`} icone="shield-checkmark-outline" cor={estado.sucesso} />
          </View>
          <View className="flex-row flex-wrap gap-2">
            <Chip rotulo="Ver abertas" ativo={false} onPress={() => verNaLista({ situacao: 'abertas' })} />
            <Chip rotulo="Ver aguardando" ativo={false} onPress={() => verNaLista({ situacao: 'aguardando' })} />
            <Chip rotulo="Ver ainda pendentes" ativo={false} onPress={() => verNaLista({ situacao: 'pendentes' })} />
            <Chip rotulo="Ver corrigidas" ativo={false} onPress={() => verNaLista({ situacao: 'todas', presenca: 'sairam' })} />
          </View>

          <Secao titulo="Pendências por loja" texto="Toque na loja para detalhar.">
            <Cartao style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
              {d.por_loja.length ? (
                d.por_loja.map((l) => (
                  <Pressionavel key={l.valor_filtro} onPress={() => verNaLista({ loja: l.valor_filtro })} escala={0.99} style={{ paddingVertical: 10, gap: 6 }}>
                    <View className="flex-row items-center justify-between gap-3">
                      <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                        {l.loja ?? '—'}
                      </Texto>
                      <Texto variante="legenda">{`${l.abertas} aberta(s) · ${reais(l.valor)}`}</Texto>
                    </View>
                    <Barra
                      partes={[
                        { pct: (l.abertas * 100) / maiorLoja, cor: estado.alerta },
                        { pct: (l.pendentes * 100) / maiorLoja, cor: estado.perigo },
                      ]}
                    />
                    {l.pendentes || l.aguardando ? (
                      <Texto variante="legenda" tom="suave">
                        {`${l.pendentes} ainda pendente(s) · ${l.aguardando} aguardando`}
                      </Texto>
                    ) : null}
                  </Pressionavel>
                ))
              ) : (
                <Texto variante="legenda" tom="fraco" style={{ paddingVertical: 10 }}>
                  Nenhuma pendência no filtro.
                </Texto>
              )}
            </Cartao>
          </Secao>

          <Secao titulo="Por tipo de erro" texto="Abertas e marcadas como resolvidas.">
            <Cartao style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
              {d.por_tipo.map((t) => (
                <Pressionavel key={t.tipo} onPress={() => verNaLista({ tipo: t.tipo })} escala={0.99} style={{ paddingVertical: 10, gap: 6 }}>
                  <Texto variante="legenda">{t.tipo || '—'}</Texto>
                  <Barra
                    partes={[
                      { pct: (t.abertas * 100) / maiorTipo, cor: estado.alerta },
                      { pct: (t.tratadas * 100) / maiorTipo, cor: estado.sucesso },
                    ]}
                  />
                  <Texto variante="legenda" tom="suave">
                    {`${t.abertas} aberta(s) · ${t.tratadas} tratada(s)${t.valor ? ` · ${reais(t.valor)} em aberto` : ''}`}
                  </Texto>
                </Pressionavel>
              ))}
            </Cartao>
          </Secao>

          <Secao titulo="Há quanto tempo estão abertas" texto="Pela data da venda.">
            <Cartao style={{ padding: 16, gap: 12 }}>
              {d.idade.map((i) => (
                <View key={i.rotulo} style={{ gap: 6 }}>
                  <View className="flex-row justify-between">
                    <Texto variante="legenda">{i.rotulo}</Texto>
                    <Texto variante="legenda">{numero(i.n)}</Texto>
                  </View>
                  <Barra partes={[{ pct: (i.n * 100) / maiorIdade, cor: estado.alerta }]} />
                </View>
              ))}
            </Cartao>
          </Secao>

          <Secao titulo="Resolvidas por dia" texto={`${d.ritmo_total} nos últimos 30 dias`}>
            <Cartao style={{ padding: 16, gap: 8 }}>
              <View accessible accessibilityLabel={`${d.ritmo_total} linhas resolvidas nos últimos 30 dias`} style={{ flexDirection: 'row', alignItems: 'flex-end', height: 72, gap: 2 }}>
                {d.ritmo.map((r) => (
                  <View key={r.dia} style={{ flex: 1, height: Math.max(2, (r.n * 72) / maiorRitmo), borderRadius: 2, backgroundColor: r.n ? estado.sucesso : '#9CA3AF55' }} />
                ))}
              </View>
              <View className="flex-row justify-between">
                <Texto variante="legenda" tom="fraco">
                  {d.ritmo[0] ? d.ritmo[0].dia.slice(5).split('-').reverse().join('/') : ''}
                </Texto>
                <Texto variante="legenda" tom="fraco">
                  hoje
                </Texto>
              </View>
            </Cartao>
          </Secao>

          <Secao titulo="Quem tratou" texto="Marcadas como resolvidas e o que o SAP confirmou.">
            <Cartao style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
              {d.quem.length ? (
                d.quem.map((p) => (
                  <View key={p.nome} style={{ paddingVertical: 8, gap: 2 }}>
                    <View className="flex-row justify-between gap-3">
                      <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                        {p.nome}
                      </Texto>
                      <Texto variante="corpoForte">{numero(p.n)}</Texto>
                    </View>
                    <Texto variante="legenda" tom="suave">
                      {`${p.corrigidas} corrigida(s) · ${p.aguardando} aguardando · ${p.pendentes} ainda pendente(s)`}
                    </Texto>
                  </View>
                ))
              ) : (
                <Texto variante="legenda" tom="fraco" style={{ paddingVertical: 8 }}>
                  Ninguém marcou linha como resolvida no filtro.
                </Texto>
              )}
            </Cartao>
          </Secao>

          {d.resolvidas_pendentes.length ? (
            <Secao titulo="Resolvidas, mas ainda pendentes" texto="Alguém sinalizou que resolveu, o SAP foi lido de novo e o problema continua lá.">
              <ListaCurta itens={d.resolvidas_pendentes} vazio="" />
            </Secao>
          ) : null}
          <Secao titulo="Marcadas como resolvidas" texto="As mais recentes primeiro, com o que a leitura do SAP disse depois.">
            <ListaCurta itens={d.resolvidas} vazio="Nenhuma linha marcada como resolvida no filtro." />
          </Secao>
          <Secao titulo="Maiores diferenças em aberto">
            <ListaCurta itens={d.maiores} vazio="Nada em aberto no filtro." />
          </Secao>

          <RodapeAuditoria escolhas={d} />
          <Texto variante="legenda" tom="fraco">
            {d.agenda.ativo ? `Leitura automática a cada ${d.agenda.intervalo_horas} h${d.agenda.proxima ? `, a próxima por volta de ${dataHora(d.agenda.proxima)}` : ''}.` : 'Leitura automática desligada.'}
          </Texto>
        </>
      ) : null}
    </TelaModulo>
  );
}
