/**
 * A jornada de um consultor pelo SUPERADMIN (/progresso/pessoa/<id>/): a trilha com os números do comitê,
 * a decisão do pedido em análise, os lançamentos (última promoção, resultado, satisfação e a correção de
 * qualidade/assiduidade), as advertências e os pedidos. Tudo pelas views do portal.
 */
import * as Haptics from 'expo-haptics';
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, Platform, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { DecidirPedido, TrilhaJornada } from '@/components/modulos/progresso/jornada';
import { Botao, BotaoIcone, Campo, Cartao, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAdvertencia, useDecidirPedido, useJornadaPessoa, useSalvarLancamentos } from '@/hooks/modulos/progresso';
import { mensagemDoErro } from '@/services/api';
import type { JornadaPessoa } from '@/services/modulos/progresso';
import { dataHora } from '@/utils/formatar';

function vibrar() {
  if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
}

/** AAAA-MM-DD → DD/MM/AAAA. */
function br(iso: string | null | undefined) {
  if (!iso) return '—';
  const [a, m, d] = iso.split('-');
  return `${d}/${m}/${a}`;
}

/** DD/MM/AAAA (ou AAAA-MM-DD) → AAAA-MM-DD; vazio fica vazio; torto devolve null. */
function paraIso(texto: string) {
  const t = texto.trim();
  if (!t) return '';
  if (/^\d{4}-\d{2}-\d{2}$/.test(t)) return t;
  const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(t);
  return m ? `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}` : null;
}

function texto(n: number | null) {
  return n == null ? '' : String(n).replace('.', ',');
}

function Lancamentos({ dados }: { dados: JornadaPessoa }) {
  const salvar = useSalvarLancamentos(dados.pessoa.id);
  const l = dados.lancamentos;
  const [promocao, setPromocao] = useState(l.ultima_promocao ? br(l.ultima_promocao) : '');
  const [resultado, setResultado] = useState(texto(l.resultado_media));
  const [referencia, setReferencia] = useState(l.resultado_referencia);
  const [satisfacao, setSatisfacao] = useState(texto(l.satisfacao_nota));
  const [qualidade, setQualidade] = useState(texto(l.qualidade_manual));
  const [assiduidade, setAssiduidade] = useState(texto(l.assiduidade_manual));
  const [corrigir, setCorrigir] = useState(l.qualidade_manual != null || l.assiduidade_manual != null);

  function gravar() {
    const data = paraIso(promocao);
    if (data == null) {
      Alert.alert('Data inválida', 'Use DD/MM/AAAA na última promoção.');
      return;
    }
    salvar.mutate(
      { ultima_promocao: data, resultado_media: resultado, resultado_referencia: referencia, satisfacao_nota: satisfacao, qualidade_manual: qualidade, assiduidade_manual: assiduidade },
      { onSuccess: (r) => (vibrar(), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não salvei', mensagemDoErro(e)) },
    );
  }

  return (
    <Cartao style={{ padding: 16, gap: 12 }}>
      <Texto variante="titulo3">Lançar dados da jornada</Texto>
      <Campo rotulo="Última promoção (DD/MM/AAAA)" icone="calendar-outline" value={promocao} onChangeText={setPromocao} keyboardType="numbers-and-punctuation" ajuda={`Vazio = admissão ${br(l.admissao)}`} />
      <Campo rotulo="Resultado (%)" value={resultado} onChangeText={setResultado} keyboardType="decimal-pad" placeholder="ex.: 104,5" ajuda="Vazio = comissionamento." />
      <Campo rotulo="Meses da média" value={referencia} onChangeText={setReferencia} placeholder="jun–nov/26" />
      <Campo rotulo="Satisfação do cliente (nota de 0 a 5)" value={satisfacao} onChangeText={setSatisfacao} keyboardType="decimal-pad" placeholder="ex.: 4,6" />
      <Botao titulo={corrigir ? 'Esconder correção manual' : 'Corrigir Qualidade ou Assiduidade à mão'} variante="fantasma" tamanho="sm" onPress={() => setCorrigir(!corrigir)} />
      {corrigir ? (
        <>
          <Texto variante="legenda" tom="suave">
            Vazio usa o automático (D-1 e ponto). Preenchido, o número lançado vale.
          </Texto>
          <Campo rotulo="% de erro (D-1)" value={qualidade} onChangeText={setQualidade} keyboardType="decimal-pad" />
          <Campo rotulo="% de absenteísmo" value={assiduidade} onChangeText={setAssiduidade} keyboardType="decimal-pad" />
        </>
      ) : null}
      <Botao titulo="Salvar" icone="checkmark" onPress={gravar} carregando={salvar.isPending} />
    </Cartao>
  );
}

function Advertencias({ dados }: { dados: JornadaPessoa }) {
  const mudar = useAdvertencia(dados.pessoa.id);
  const [dia, setDia] = useState('');
  const [motivo, setMotivo] = useState('');

  function registrar() {
    const data = paraIso(dia);
    if (!data) {
      Alert.alert('Data inválida', 'Informe a data da advertência (DD/MM/AAAA).');
      return;
    }
    mudar.mutate({ data, motivo }, { onSuccess: (r) => (setDia(''), setMotivo(''), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  }

  function apagar(id: number) {
    Alert.alert('Apagar esta advertência?', undefined, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Apagar', style: 'destructive', onPress: () => mudar.mutate({ apagar: id }, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <Cartao style={{ padding: 16, gap: 10 }}>
      <Texto variante="titulo3">Advertências</Texto>
      {dados.advertencias.length ? (
        dados.advertencias.map((a) => (
          <View key={a.id} className="flex-row items-center gap-2">
            <View className="flex-1">
              <Texto variante="corpoForte">{br(a.data)}</Texto>
              {a.motivo ? (
                <Texto variante="legenda" tom="suave">
                  {a.motivo}
                </Texto>
              ) : null}
            </View>
            <BotaoIcone icone="trash-outline" rotulo="Apagar advertência" cor={estado.perigo} onPress={() => apagar(a.id)} />
          </View>
        ))
      ) : (
        <Texto variante="legenda" tom="fraco">
          Nenhuma advertência registrada.
        </Texto>
      )}
      <Campo rotulo="Data (DD/MM/AAAA)" icone="calendar-outline" value={dia} onChangeText={setDia} keyboardType="numbers-and-punctuation" />
      <Campo rotulo="Motivo" value={motivo} onChangeText={setMotivo} />
      <Botao titulo="Registrar advertência" variante="secundario" icone="alert-circle-outline" onPress={registrar} carregando={mudar.isPending} />
    </Cartao>
  );
}

export default function PessoaCarreira() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data, isPending, error, refetch, isRefetching } = useJornadaPessoa(Number(id));
  const decidir = useDecidirPedido();
  const emAnalise = data?.pedidos.find((p) => p.situacao === 'ANALISE');

  return (
    <TelaModulo titulo={data?.pessoa.nome ?? 'Plano de Carreira'} subtitulo="Jornada vista pelo SUPERADMIN (com os números do comitê)" esqueleto="detalhe" carregando={isPending} erro={data ? undefined : error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data ? (
        <>
          {emAnalise ? (
            <Cartao style={{ padding: 16, gap: 10 }}>
              <Texto variante="titulo3">Pedido de promoção</Texto>
              <Texto variante="legenda" tom="suave">
                Desde {dataHora(emAnalise.criado_em)} — cumpriu os {data.total} requisitos.
              </Texto>
              <DecidirPedido
                pedido={{ ...emAnalise, requisitos: [] }}
                nome={data.pessoa.nome ?? ''}
                ocupado={decidir.isPending}
                aoDecidir={(decisao, parecer) =>
                  decidir.mutate({ pedido: emAnalise.id, decisao, parecer }, { onSuccess: (r) => (vibrar(), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })
                }
              />
            </Cartao>
          ) : null}
          <TrilhaJornada jornada={data} euMesmo={false} />
          <Lancamentos key={JSON.stringify(data.lancamentos)} dados={data} />
          <Advertencias dados={data} />
          {data.pedidos.length ? (
            <Cartao style={{ padding: 16, gap: 6 }}>
              <Texto variante="titulo3">Pedidos</Texto>
              {data.pedidos.map((p) => (
                <Texto key={p.id} variante="legenda" tom="suave">
                  {dataHora(p.criado_em).split(' ')[0]} · {p.situacao_nome}
                  {p.decidido_por ? ` por ${p.decidido_por.split(' ')[0]}` : ''}
                  {p.parecer ? ` — “${p.parecer.slice(0, 90)}”` : ''}
                </Texto>
              ))}
            </Cartao>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
