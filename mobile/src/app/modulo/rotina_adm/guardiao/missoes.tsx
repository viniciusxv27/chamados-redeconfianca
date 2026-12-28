import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { AvisoHomologado, AvisoLojaExtra, COR_PILAR, COR_STATUS_MISSAO, FiltroGuardiao, ICONE_MISSAO, irGuardiao, lojaDoRegistro, useFiltroGuardiao } from '@/components/modulos/rotina_adm/guardiao';
import { FotosOrganizacao } from '@/components/modulos/rotina_adm/guardiao-fotos';
import { avisarErro, avisarOk, BarraProgresso, dataCurta, Folha, IconeRedondo, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Botao, Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useGuardiao, useLancarGuardiao } from '@/hooks/modulos/rotina_adm';
import type { Guardiao, Missao } from '@/services/modulos/rotina_adm';
import { abrirNoPortal } from '@/utils/links';

const COR_CURSO: Record<string, string> = { no_prazo: estado.sucesso, pendente: '#6B7280', recusado: estado.info };

/** Missão Guardião · Minhas missões: as missões do mês, com o registro do CheckLojas e o lançamento da Segurança de Estoque. */
export default function GuardiaoMissoes() {
  const f = useFiltroGuardiao();
  const { data: g, isPending, isError, error, refetch, isRefetching } = useGuardiao(f.pessoa, f.mes, f.loja);
  const lancar = useLancarGuardiao();
  const [folha, setFolha] = useState<'checklojas' | 'estoque_total' | null>(null);
  const [obs, setObs] = useState('');
  const [valor, setValor] = useState('');
  const [chips, setChips] = useState('');
  const [data, setData] = useState('');

  function base() {
    return { pessoa: g?.gestor ? g.pessoa.id : undefined, mes: g?.mes, loja: lojaDoRegistro(g) };
  }

  function enviar(campos: { acao: string; data?: string; valor?: string; valor_chips?: string; observacao?: string }) {
    lancar.mutate(
      { ...base(), ...campos },
      {
        onSuccess: (r) => {
          setFolha(null);
          avisarOk(r.mensagem);
        },
        onError: (e) => avisarErro(e),
      },
    );
  }

  function remover(acao: 'remover_checklojas' | 'remover_estoque_total', texto: string) {
    Alert.alert('Remover?', texto, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Remover', style: 'destructive', onPress: () => enviar({ acao }) },
    ]);
  }

  function abrirFolha(qual: 'checklojas' | 'estoque_total', m: Missao, gg: Guardiao) {
    setFolha(qual);
    setObs(m.lancamento?.observacao ?? '');
    setValor(m.lancamento?.valor !== null && m.lancamento?.valor !== undefined ? String(m.lancamento.valor).replace('.', ',') : '');
    setChips(m.lancamento?.valor_chips !== null && m.lancamento?.valor_chips !== undefined ? String(m.lancamento.valor_chips).replace('.', ',') : '');
    setData(qual === 'estoque_total' ? (m.lancamento?.data ?? gg.hoje) : gg.fim);
  }

  return (
    <TelaModulo
      titulo="Minhas missões"
      subtitulo={g ? `${g.proprio ? 'Você' : g.pessoa.nome} · ${g.total_txt}/100 pts · ${g.nivel.nome}` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {g ? (
        <>
          <FiltroGuardiao guardioes={g.guardioes} pessoa={g.pessoa.id} aoPessoa={f.setPessoa} lojas={g.lojas} loja={g.loja?.id} aoLoja={f.setLoja} meses={g.meses} mes={g.mes} aoMes={f.setMes} />
          <AvisoLojaExtra g={g} />
          <AvisoHomologado g={g} />
          {g.pilares.map((p) => (
            <View key={p.chave} className="gap-3">
              <TituloSecao
                titulo={`${p.nome} · ${p.lema}`}
                direita={
                  <Texto variante="corpoForte" style={{ color: COR_PILAR[p.chave] }}>
                    {p.pontos_txt}/{p.maximo}
                  </Texto>
                }
              />
              {p.missoes.map((m) => (
                <Cartao key={m.chave} style={{ padding: 14, gap: 10 }}>
                  <View className="flex-row items-start gap-3">
                    <IconeRedondo icone={ICONE_MISSAO[m.chave] ?? 'ellipse-outline'} cor={COR_PILAR[p.chave]} />
                    <View className="flex-1 gap-0.5">
                      <Texto variante="corpoForte">
                        {String(m.numero).padStart(2, '0')}. {m.nome}
                      </Texto>
                      <Texto variante="legenda" tom="suave">
                        {m.descricao}
                      </Texto>
                    </View>
                    <Texto variante="titulo3">
                      {m.pontos_txt}
                      <Texto variante="legenda" tom="suave">
                        /{m.maximo}
                      </Texto>
                    </Texto>
                  </View>
                  <BarraProgresso valor={m.pct_barra} cor={COR_PILAR[p.chave]} />
                  <View className="flex-row items-center gap-2">
                    <Texto variante="legenda" tom="suave" className="flex-1">
                      {m.resumo}
                    </Texto>
                    <Selo texto={m.status_nome} cor={COR_STATUS_MISSAO[m.status]} />
                  </View>
                  {m.aviso ? (
                    <Texto variante="legenda" style={{ color: estado.info }}>
                      {m.aviso}
                    </Texto>
                  ) : null}
                  <Extra m={m} g={g} aoAbrir={(q) => abrirFolha(q, m, g)} aoRemover={remover} />
                </Cartao>
              ))}
            </View>
          ))}
        </>
      ) : null}

      <Folha aberta={folha === 'checklojas'} titulo="Registrar CheckLojas" aoFechar={() => setFolha(null)}>
        {g?.gestor && !g.mes_atual ? <Campo value={data} onChangeText={setData} rotulo="Feito em (AAAA-MM-DD)" placeholder={g.fim} maxLength={10} keyboardType="numbers-and-punctuation" /> : null}
        <Campo value={obs} onChangeText={setObs} rotulo="Observação (opcional)" placeholder="O que a inspeção encontrou" maxLength={2000} multiline />
        <Botao
          titulo="Registrar CheckLojas"
          icone="clipboard-outline"
          carregando={lancar.isPending}
          onPress={() => enviar({ acao: 'checklojas', observacao: obs, data: g?.gestor && !g.mes_atual ? data : undefined })}
        />
      </Folha>

      <Folha aberta={folha === 'estoque_total'} titulo="Segurança de Estoque · contagem do mês" aoFechar={() => setFolha(null)}>
        {g?.minimo_estoque_chips ? <Campo value={chips} onChangeText={setChips} rotulo="Chips (%)" placeholder="Ex.: 97" keyboardType="decimal-pad" maxLength={6} /> : null}
        <Campo value={valor} onChangeText={setValor} rotulo={g?.minimo_estoque_chips ? 'Demais categorias (%)' : 'Conformidade (%)'} placeholder="Ex.: 92,5" keyboardType="decimal-pad" maxLength={6} />
        <Campo value={data} onChangeText={setData} rotulo="Data da contagem (AAAA-MM-DD)" maxLength={10} keyboardType="numbers-and-punctuation" />
        <Campo value={obs} onChangeText={setObs} rotulo="Observação" maxLength={2000} multiline />
        <Texto variante="legenda" tom="fraco">
          {!g ? '' : g.minimo_estoque_chips ? `Chips a partir de ${g.minimo_estoque_chips}% e demais categorias a partir de ${g.minimo_estoque_total}%, os dois juntos, valem os 10 pontos.` : `${g.minimo_estoque_total}% ou mais vale os 20 pontos.`}
        </Texto>
        <Botao titulo="Salvar" icone="save-outline" desativado={!valor.trim() || (!!g?.minimo_estoque_chips && !chips.trim())} carregando={lancar.isPending} onPress={() => enviar({ acao: 'estoque_total', valor, valor_chips: g?.minimo_estoque_chips ? chips : undefined, data, observacao: obs })} />
      </Folha>
    </TelaModulo>
  );
}

function Extra({
  m,
  g,
  aoAbrir,
  aoRemover,
}: {
  m: Missao;
  g: Guardiao;
  aoAbrir: (q: 'checklojas' | 'estoque_total') => void;
  aoRemover: (acao: 'remover_checklojas' | 'remover_estoque_total', texto: string) => void;
}) {
  if (m.chave === 'checklojas' && g.loja) {
    if (m.lancamento) {
      return (
        <View className="gap-2">
          {m.lancamento.observacao ? (
            <Texto variante="legenda" tom="suave">
              “{m.lancamento.observacao}”
            </Texto>
          ) : null}
          {g.gestor && !g.homologado ? <Botao titulo="Desfazer registro" icone="arrow-undo-outline" variante="fantasma" tamanho="sm" onPress={() => aoRemover('remover_checklojas', 'Remover o registro do CheckLojas deste mês?')} /> : null}
        </View>
      );
    }
    return !g.homologado && ((g.pode_marcar && g.mes_atual) || g.gestor) ? <Botao titulo="Registrar CheckLojas" icone="clipboard-outline" tamanho="sm" onPress={() => aoAbrir('checklojas')} /> : null;
  }
  if (m.chave === 'estoque_total' && g.loja) {
    return (
      <View className="gap-2">
        {m.indices?.length ? (
          <View className="flex-row gap-2">
            {m.indices.map((i) => (
              <View key={i.nome} className="flex-1 gap-0.5" style={{ padding: 10, borderRadius: 10, borderWidth: 1, borderColor: i.ok ? estado.sucesso : estado.perigo }}>
                <Texto variante="legenda" tom="suave" numberOfLines={1}>
                  {i.nome}
                </Texto>
                <Texto variante="corpoForte" style={{ color: i.ok ? estado.sucesso : estado.perigo }}>
                  {i.valor_txt}%
                </Texto>
                <Texto variante="legenda" tom="fraco">
                  mínimo {i.minimo}%
                </Texto>
              </View>
            ))}
          </View>
        ) : null}
        {m.lancamento ? (
          <Texto variante="legenda" tom="suave">
            Lançado por {m.lancamento.lancado_por || '—'} em {dataCurta(m.lancamento.data)}
            {m.lancamento.observacao ? ` · “${m.lancamento.observacao}”` : ''}
          </Texto>
        ) : null}
        {g.gestor && !g.homologado ? (
          <View className="flex-row gap-2">
            <Botao titulo={m.lancamento ? 'Atualizar' : 'Lançar'} icone="save-outline" tamanho="sm" onPress={() => aoAbrir('estoque_total')} />
            {m.lancamento ? (
              <Botao titulo="Remover" icone="trash-outline" variante="fantasma" tamanho="sm" onPress={() => aoRemover('remover_estoque_total', 'Remover o resultado da contagem deste mês?')} />
            ) : null}
          </View>
        ) : null}
      </View>
    );
  }
  if (m.chave === 'organizacao' && m.ambientes?.length) {
    return <FotosOrganizacao m={m} g={g} />;
  }
  if (m.chave === 'assiduidade' && m.ponto?.elegiveis) {
    const p = m.ponto;
    const dias = (lista: string[] | undefined) => (lista ?? []).map((d) => dataCurta(d)).join(', ');
    return (
      <View className="gap-1.5">
        <Texto variante="legenda" tom="suave">
          Assiduidade: {p.presenca_txt}/5 · {p.cumpridos} de {p.elegiveis} dias
        </Texto>
        <Texto variante="legenda" tom="suave">
          Pontualidade: {p.pontual_txt}/5 · {p.conformes} de {p.trabalhados} dias
        </Texto>
        {p.faltas?.length ? (
          <Texto variante="legenda" style={{ color: estado.perigo }}>
            Dias sem nenhuma batida: {dias(p.faltas)}
          </Texto>
        ) : null}
        {p.atrasos?.length ? (
          <Texto variante="legenda" style={{ color: estado.alerta }}>
            Atraso ou saída antecipada: {p.atrasos.map((a) => `${dataCurta(a.data)} (${a.minutos} min)`).join(', ')}
          </Texto>
        ) : null}
        {p.esquecidos?.length ? (
          <Texto variante="legenda" tom="suave">
            Batida esquecida (fora da pontualidade): {dias(p.esquecidos)}
          </Texto>
        ) : null}
        <Texto variante="legenda" tom="fraco">
          Tolerância de 10 minutos no dia. Falta justificada sai da conta quando o DP lança o abono no ponto.
        </Texto>
      </View>
    );
  }
  if (m.chave === 'evolucao' && m.cursos?.length) {
    return (
      <View className="gap-2">
        {m.cursos.map((c) => (
          <View key={c.id} className="flex-row items-center gap-2">
            <Texto variante="legenda" className="flex-1">
              {c.titulo} · prazo {dataCurta(c.prazo)}
            </Texto>
            <Selo texto={c.rotulo} cor={COR_CURSO[c.situacao] ?? estado.perigo} />
          </View>
        ))}
      </View>
    );
  }
  if (m.chave === 'lvut' && g.loja) {
    return <Botao titulo="Explorar os quatro pilares de proteção" icone="shield-outline" variante="fantasma" tamanho="sm" onPress={() => irGuardiao('lvut', g)} />;
  }
  if (m.chave === 'recuperacao' && m.abertas?.length) {
    return (
      <View className="gap-2">
        {m.abertas.map((c) => (
          <View key={c.id} className="flex-row items-center gap-2">
            <Texto variante="legenda" className="flex-1">
              {c.categoria_nome} · {dataCurta(c.data)}
            </Texto>
            <Selo texto={`${c.divergencias} divergência(s)`} cor={estado.perigo} />
          </View>
        ))}
        <Botao titulo="Regularizar" icone="lock-open-outline" variante="fantasma" tamanho="sm" onPress={() => irGuardiao('lvut', g)} />
      </View>
    );
  }
  if (m.chave === 'agenda' && m.detalhe) {
    return (
      <View className="gap-1">
        <Texto variante="legenda" tom="suave">
          Check-list diário da loja (até o horário): {m.detalhe.check_ok} de {m.detalhe.check_prev}
        </Texto>
        {m.detalhe.dem_prev ? (
          <Texto variante="legenda" tom="suave">
            Demandas atribuídas (até o prazo): {m.detalhe.dem_ok ?? 0} de {m.detalhe.dem_prev}
          </Texto>
        ) : null}
        <Texto variante="legenda" tom="suave">
          Rotina ADM (concluída no dia){m.detalhe.tem_rotina ? '' : ' · sem rotina ativa'}: {m.detalhe.rot_ok} de {m.detalhe.rot_prev}
        </Texto>
      </View>
    );
  }
  if (m.chave === 'melhoria') {
    return <Botao titulo="Enviar uma ideia no Inovar" icone="bulb-outline" variante="fantasma" tamanho="sm" onPress={() => void abrirNoPortal(m.link || '/rotina-adm/guardiao/inovar/', 'Inovar')} />;
  }
  if (m.link) {
    const link = m.link;
    return <Botao titulo="Ver a origem" icone="open-outline" variante="fantasma" tamanho="sm" onPress={() => void abrirNoPortal(link)} />;
  }
  return null;
}
