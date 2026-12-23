/**
 * Faltas da semana (/ponto/faltas/ do portal): falta = dia previsto sem nenhuma batida
 * (tangerino/alerta_faltas.py). Prévia por loja, a quem vai cada aviso e, para o SUPERADMIN,
 * a configuração do alerta semanal e o "mandar agora" — os dois pela própria view da web.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { CampoHora, EscolhaEmChips } from '@/components/modulos/ponto/campos';
import { Alternar } from '@/components/modulos/ponto/folha';
import { Numero, SeletorTexto } from '@/components/modulos/ponto/gestao';
import { dataCurta, Faixa } from '@/components/modulos/ponto/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { NomeColaborador } from '@/components/modulos/usuarios/nome-colaborador';
import { Botao, Campo, Cartao, Chip, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useAcaoFaltas, useFaltas } from '@/hooks/modulos/ponto';
import { mensagemDoErro } from '@/services/api';
import type { Faltas } from '@/services/modulos/ponto';
import { dataHora } from '@/utils/formatar';

export default function FaltasDaSemana() {
  const [semana, setSemana] = useState('');
  const { data, isPending, isError, error, refetch, isRefetching } = useFaltas(semana);
  const [aberta, setAberta] = useState<number | null>(null);
  const [verTexto, setVerTexto] = useState(false);

  return (
    <TelaModulo titulo="Faltas da semana" subtitulo="Dia previsto sem nenhuma batida" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <SeletorTexto
            rotulo="Semana"
            opcoes={data.semanas.map((s) => ({ valor: s.inicio, nome: `${dataCurta(s.inicio)} a ${dataCurta(s.fim, true)}` }))}
            valor={semana || data.inicio}
            aoEscolher={setSemana}
            todos={null}
          />
          {data.aviso.erro ? <Faixa icone="cloud-offline-outline" texto={data.aviso.erro} cor={estado.alerta} /> : null}
          <View className="flex-row flex-wrap gap-3">
            <Numero rotulo="Faltas" valor={data.faltas} cor={data.faltas ? estado.perigo : estado.sucesso} />
            <Numero rotulo="Pessoas" valor={data.pessoas} />
            <Numero rotulo="Lojas" valor={data.lojas.length} />
          </View>
          {data.lojas.length ? (
            data.lojas.map((l, i) => (
              <Entrada key={`${l.setor_id ?? 'sem'}-${l.nome}`} indice={i < 8 ? i : 0}>
                <Cartao onPress={() => setAberta(aberta === i ? null : i)} style={{ padding: 14, gap: 8 }}>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {l.nome}
                    </Texto>
                    <Selo texto={`${l.faltas} falta${l.faltas > 1 ? 's' : ''}`} cor={estado.perigo} />
                  </View>
                  <Texto variante="legenda" tom="fraco">
                    Aviso: {l.destino}
                  </Texto>
                  {l.pessoas.map((p) => (
                    <NomeColaborador key={p.id} id={p.id} nome={`${p.nome}: ${p.dias.map((d) => dataCurta(d)).join(', ')}`} variante="legenda" tom="suave" />
                  ))}
                  {aberta === i && l.texto ? (
                    <Texto variante="legenda" tom="fraco" selectable>
                      {l.texto}
                    </Texto>
                  ) : null}
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="checkmark-done-outline" titulo="Nenhuma falta na semana" />
          )}
          {/* O gerente recebe só a loja dele: sem a mensagem geral e sem quem a recebe. */}
          {data.texto_dp ? (
          <Cartao style={{ padding: 14, gap: 8 }}>
            <Botao titulo={verTexto ? 'Esconder a mensagem do DP' : 'Ver a mensagem do DP'} variante="fantasma" tamanho="sm" icone="chatbox-ellipses-outline" onPress={() => setVerTexto(!verTexto)} />
            {verTexto ? (
              <Texto variante="legenda" tom="suave" selectable>
                {data.texto_dp}
              </Texto>
            ) : null}
            <Texto variante="legenda" tom="fraco">
              DP com WhatsApp: {data.dp_com_telefone.length ? data.dp_com_telefone.join(', ') : 'ninguém'}
            </Texto>
          </Cartao>
          ) : null}
          {data.pode_configurar ? <Configurar dados={data} semana={semana || data.inicio} /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

function Configurar({ dados, semana }: { dados: Faltas; semana: string }) {
  const acao = useAcaoFaltas();
  const c = dados.config;
  const [ativo, setAtivo] = useState(c.ativo);
  const [gerentes, setGerentes] = useState(c.gerentes);
  const [grupo, setGrupo] = useState(c.grupo_da_loja);
  const [dia, setDia] = useState(String(c.dia_semana));
  const [hora, setHora] = useState(c.hora_envio ?? '09:00');
  const [orientacao, setOrientacao] = useState(c.orientacao);
  const [dp, setDp] = useState<number[]>(c.dp);
  const [reenviar, setReenviar] = useState(false);
  const nomes = new Map(dados.pessoas_dp.map((p) => [p.id, p.nome]));

  function salvar() {
    acao.mutate(
      { secao: 'config', ativo, gerentes, grupo_da_loja: grupo, dia_semana: Number(dia), hora_envio: hora, orientacao, dp },
      { onSuccess: (r) => Alert.alert('Alerta de faltas', r.mensagem), onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)) },
    );
  }

  function mandar(paraMim: boolean) {
    Alert.alert(
      paraMim ? 'Mandar só para você?' : 'Mandar o alerta agora?',
      paraMim ? 'Vai o resumo geral para o seu WhatsApp (teste).' : 'O DP e os gestores das lojas recebem as faltas desta semana no WhatsApp.',
      [
        { text: 'Voltar', style: 'cancel' },
        {
          text: 'Mandar',
          onPress: () =>
            acao.mutate(
              { secao: 'enviar', semana, ...(paraMim ? { para: 'eu' as const } : {}), reenviar },
              { onSuccess: (r) => Alert.alert('Alerta de faltas', r.mensagem), onError: (e) => Alert.alert('Não foi enviado', mensagemDoErro(e)) },
            ),
        },
      ],
    );
  }

  return (
    <>
      <Cartao style={{ padding: 16, gap: 12 }}>
        <Texto variante="titulo3">Alerta semanal</Texto>
        {dados.sem_canal ? <Faixa icone="logo-whatsapp" texto="O WhatsApp (Evolution) não está configurado neste servidor: nada sai daqui." cor={estado.alerta} /> : null}
        <Alternar rotulo="Alerta automático ligado" valor={ativo} aoMudar={setAtivo} />
        <Alternar rotulo="Avisar o gestor de cada loja" valor={gerentes} aoMudar={setGerentes} />
        <Alternar rotulo="Mandar também no grupo de gestão da loja" valor={grupo} aoMudar={setGrupo} />
        <EscolhaEmChips rotulo="Dia do envio" opcoes={dados.dias.map((d) => ({ valor: String(d.valor), rotulo: d.rotulo }))} valor={dia} aoEscolher={setDia} />
        <CampoHora rotulo="Horário" valor={hora} aoMudar={setHora} />
        <Campo rotulo="Orientação no fim da mensagem do gestor" value={orientacao} onChangeText={setOrientacao} multiline maxLength={1000} />
        <Seletor
          rotulo="Quem do DP recebe o geral"
          placeholder="Adicionar pessoa"
          itens={dados.pessoas_dp.filter((p) => !dp.includes(p.id)).map((p) => ({ id: p.id, nome: p.nome, detalhe: p.detalhe ?? undefined }))}
          valor={null}
          aoEscolher={(id) => setDp([...dp, id])}
        />
        {dp.length ? (
          <View className="flex-row flex-wrap gap-2">
            {dp.map((id) => (
              <Chip key={id} rotulo={`${nomes.get(id) ?? `#${id}`}  ✕`} ativo onPress={() => setDp(dp.filter((x) => x !== id))} />
            ))}
          </View>
        ) : null}
        <Botao titulo="Salvar configuração" icone="save-outline" carregando={acao.isPending && acao.variables?.secao === 'config'} onPress={salvar} />
      </Cartao>
      <Cartao style={{ padding: 16, gap: 12 }}>
        <Texto variante="titulo3">Mandar agora</Texto>
        <Alternar rotulo="Reenviar para quem já recebeu esta semana" valor={reenviar} aoMudar={setReenviar} />
        <View className="flex-row gap-2">
          <View className="flex-1">
            <Botao titulo="Só para mim" variante="secundario" icone="person-outline" carregando={acao.isPending && acao.variables?.secao === 'enviar'} onPress={() => mandar(true)} />
          </View>
          <View className="flex-1">
            <Botao titulo="Para todos" icone="send-outline" carregando={acao.isPending && acao.variables?.secao === 'enviar'} onPress={() => mandar(false)} />
          </View>
        </View>
        {dados.envios.length ? (
          <View className="gap-2 pt-1">
            <Texto variante="rotulo" tom="suave">
              Últimos envios
            </Texto>
            {dados.envios.map((e, i) => (
              <Texto key={`${e.quando}-${i}`} variante="legenda" tom={e.enviado ? 'suave' : 'perigo'}>
                {dataHora(e.quando)} · {e.destino}
                {e.para ? ` (${e.para})` : ''} · {e.periodo} · {e.faltas} falta(s){e.enviado ? '' : ` · não saiu${e.detalhe ? `: ${e.detalhe}` : ''}`}
              </Texto>
            ))}
          </View>
        ) : null}
      </Cartao>
    </>
  );
}
