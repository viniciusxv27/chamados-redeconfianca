import * as Clipboard from 'expo-clipboard';
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Share, View } from 'react-native';

import { confirmar, Faixa, Interruptor, irParaLoja, Secao, SeloSituacao, TelaDetalheCameras } from '@/components/modulos/cameras/pecas';
import { LinhaValor } from '@/components/modulos/comum';
import { Botao, Campo, Cartao, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useConectarApi, useConexaoDireta, useGravadorCameras, useInstaladorGravador, useSalvarGravador, useTokenGravador } from '@/hooks/modulos/cameras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { EdicaoGravador, Gravador } from '@/services/modulos/cameras';
import { dataHora, tempoRelativo } from '@/utils/formatar';

/**
 * Ajustes da loja (cameras/views.py gravador_editar): loja, setor, gravador e RTSP, horário, matinal, alertas
 * e quantas câmeras; e o que mexe com o agente — token novo e link do instalador. A senha nunca volta: em branco mantém.
 */
export default function GravadorCameras() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const { data, isPending, error, refetch, isRefetching } = useGravadorCameras(numero);
  return (
    <TelaDetalheCameras titulo={data?.loja ?? 'Ajustes da loja'} caminhoWeb={data?.caminho_web} carregando={isPending} erro={error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data ? <Formulario key={data.id} g={data} /> : null}
    </TelaDetalheCameras>
  );
}

const so = (v: string | null | undefined) => v ?? '';

function Formulario({ g }: { g: Gravador }) {
  const cores = useCores();
  const salvar = useSalvarGravador(g.id);
  const [f, setF] = useState({
    loja: g.loja,
    coordenador: g.coordenador,
    serial: g.serial,
    usuario: g.usuario,
    senha: '',
    ip_local: g.ip_local,
    porta_rtsp: String(g.porta_rtsp),
    caminho_rtsp: g.caminho_rtsp,
    tem_equipamento: g.tem_equipamento,
    setor: g.setor?.id ?? 0,
    abre_as: so(g.abre_as),
    fecha_as: so(g.fecha_as),
    matinal_inicio: so(g.matinal_inicio),
    matinal_fim: so(g.matinal_fim),
    matinal_minutos: String(g.matinal_minutos),
    tolerancia_horario: String(g.tolerancia_horario),
    alerta_fora_horario: g.alerta_fora_horario,
    alerta_permanencia: g.alerta_permanencia,
    canais: String(g.canais),
  });
  const mudar = <K extends keyof typeof f>(k: K, v: (typeof f)[K]) => setF((a) => ({ ...a, [k]: v }));
  const setores = [{ id: 0, nome: 'Nenhum' }, ...g.setores];

  async function gravar() {
    const ok = await confirmar('Salvar a loja?', 'O agente da loja passa a usar os ajustes novos (endereço, câmeras, horário) no próximo sinal.', 'Salvar');
    if (!ok) return;
    const corpo: EdicaoGravador = { ...f, setor: f.setor || '' };
    if (!f.senha) delete corpo.senha;
    salvar.mutate(corpo, { onSuccess: () => mudar('senha', '') });
  }

  return (
    <>
      <Cartao style={{ padding: 16, gap: 8 }}>
        <View className="flex-row flex-wrap items-center gap-2">
          <SeloSituacao situacao={g.situacao} rotulo={g.versao_agente ? `Agente ${g.versao_agente}` : 'Sem agente'} />
          <Botao titulo="Ver a loja" icone="videocam-outline" tamanho="sm" variante="fantasma" onPress={() => irParaLoja(g.id)} />
        </View>
        {g.erro_agente ? (
          <Texto variante="legenda" tom="perigo">
            {g.erro_agente}
          </Texto>
        ) : null}
      </Cartao>

      {salvar.isError ? <Faixa icone="alert-circle-outline" cor={estado.perigo} texto={mensagemDoErro(salvar.error)} /> : null}
      {salvar.isSuccess ? <Faixa icone="checkmark-circle-outline" cor={estado.sucesso} texto={salvar.data.mensagem} /> : null}

      <Secao icone="storefront-outline" titulo="Loja">
        <Campo rotulo="Loja" value={f.loja} onChangeText={(v) => mudar('loja', v)} />
        <Campo rotulo="Coordenação" value={f.coordenador} onChangeText={(v) => mudar('coordenador', v)} />
        <Seletor rotulo="Setor no portal" placeholder="Nenhum" itens={setores} valor={f.setor} aoEscolher={(v) => mudar('setor', v)} />
        <Interruptor rotulo="Loja tem gravador" valor={f.tem_equipamento} aoMudar={(v) => mudar('tem_equipamento', v)} />
      </Secao>

      <Secao icone="hardware-chip-outline" titulo="Gravador">
        <Campo rotulo="Serial" value={f.serial} onChangeText={(v) => mudar('serial', v)} autoCapitalize="characters" />
        <Campo rotulo="Usuário" value={f.usuario} onChangeText={(v) => mudar('usuario', v)} autoCapitalize="none" />
        <Campo rotulo="Senha" senha placeholder={g.tem_senha ? 'Em branco mantém a atual' : 'Sem senha guardada'} value={f.senha} onChangeText={(v) => mudar('senha', v)} autoCapitalize="none" />
        <Campo rotulo="IP do gravador na loja" value={f.ip_local} onChangeText={(v) => mudar('ip_local', v)} autoCapitalize="none" keyboardType="numbers-and-punctuation" />
        <Campo rotulo="Porta RTSP" value={f.porta_rtsp} onChangeText={(v) => mudar('porta_rtsp', v)} keyboardType="number-pad" />
        <Campo rotulo="Caminho RTSP" value={f.caminho_rtsp} onChangeText={(v) => mudar('caminho_rtsp', v)} autoCapitalize="none" />
        <Campo rotulo="Quantas câmeras (1 a 64)" value={f.canais} onChangeText={(v) => mudar('canais', v)} keyboardType="number-pad" />
      </Secao>

      <Secao icone="time-outline" titulo="Horário e matinal">
        <View className="flex-row gap-3">
          <View className="flex-1">
            <Campo rotulo="Abre às" placeholder="08:00" value={f.abre_as} onChangeText={(v) => mudar('abre_as', v)} keyboardType="numbers-and-punctuation" />
          </View>
          <View className="flex-1">
            <Campo rotulo="Fecha às" placeholder="20:00" value={f.fecha_as} onChangeText={(v) => mudar('fecha_as', v)} keyboardType="numbers-and-punctuation" />
          </View>
        </View>
        <Campo rotulo="Margem de abrir/fechar (min)" value={f.tolerancia_horario} onChangeText={(v) => mudar('tolerancia_horario', v)} keyboardType="number-pad" />
        <View className="flex-row gap-3">
          <View className="flex-1">
            <Campo rotulo="Matinal a partir de" placeholder="05:00" value={f.matinal_inicio} onChangeText={(v) => mudar('matinal_inicio', v)} keyboardType="numbers-and-punctuation" />
          </View>
          <View className="flex-1">
            <Campo rotulo="Matinal antes de" placeholder="09:00" value={f.matinal_fim} onChangeText={(v) => mudar('matinal_fim', v)} keyboardType="numbers-and-punctuation" />
          </View>
        </View>
        <Campo rotulo="Matinal dura ao menos (min)" value={f.matinal_minutos} onChangeText={(v) => mudar('matinal_minutos', v)} keyboardType="number-pad" />
      </Secao>

      <Secao icone="notifications-outline" titulo="Alertas da loja">
        <Interruptor rotulo="Alertar pessoa com a loja fechada" valor={f.alerta_fora_horario} aoMudar={(v) => mudar('alerta_fora_horario', v)} />
        <Interruptor rotulo="Alertar permanência longa na área" valor={f.alerta_permanencia} aoMudar={(v) => mudar('alerta_permanencia', v)} />
      </Secao>

      <Botao titulo="Salvar loja" icone="save-outline" carregando={salvar.isPending} onPress={() => void gravar()} />

      <ConexaoApi g={g} />
      <ConexaoDireta g={g} />
      <Agente g={g} />

      {g.log_agente || g.ao_vivo_situacao || g.serial_detectado ? (
        <Secao icone="pulse-outline" titulo="Diagnóstico do agente">
          {g.serial_detectado ? <LinhaValor rotulo="Serial achado na rede" valor={g.serial_detectado} /> : null}
          {g.modelo_detectado ? <LinhaValor rotulo="Modelo" valor={g.modelo_detectado} /> : null}
          {g.descoberta_em ? <LinhaValor rotulo="Descoberta" valor={dataHora(g.descoberta_em)} /> : null}
          {g.ao_vivo_situacao ? <LinhaValor rotulo="Ao vivo" valor={g.ao_vivo_situacao} /> : null}
          {g.log_agente ? (
            <View className="gap-1">
              <Texto variante="rotulo" tom="fraco">
                Fim do log{g.log_agente_em ? ` · ${tempoRelativo(g.log_agente_em)}` : ''}
              </Texto>
              <View style={{ backgroundColor: cores.superficie2, borderRadius: 10, padding: 10 }}>
                <Texto variante="legenda" selectable style={{ fontFamily: 'Courier', fontSize: 11, color: cores.texto2 }}>
                  {g.log_agente.split('\n').slice(-40).join('\n')}
                </Texto>
              </View>
            </View>
          ) : null}
        </Secao>
      ) : null}
    </>
  );
}

/** Token e instalador (cameras/views.py gravador_token e gravador_instalador). */
function Agente({ g }: { g: Gravador }) {
  const token = useTokenGravador(g.id);
  const instalador = useInstaladorGravador(g.id);
  const [copiado, setCopiado] = useState<string | null>(null);

  async function pedirToken() {
    const ok = await confirmar(
      'Gerar token novo?',
      `O agente de ${g.loja} que usa o token atual PARA de mandar imagem e alerta até receber o novo. Use só para reinstalar ou trocar o computador da loja.`,
      'Gerar token',
      true,
    );
    if (ok) token.mutate();
  }

  async function pedirInstalador() {
    const ok = await confirmar('Gerar o link do instalador?', `Sai um link de 1 hora para baixar o instalador de ${g.loja} (o código da loja vale 7 dias). Mande para quem vai instalar no computador da loja.`, 'Gerar link');
    if (ok) instalador.mutate();
  }

  async function copiar(texto: string, qual: string) {
    await Clipboard.setStringAsync(texto);
    setCopiado(qual);
  }

  return (
    <Secao icone="key-outline" titulo="Agente da loja" cor={estado.alerta}>
      <LinhaValor rotulo="Token" valor={g.tem_token ? 'Gerado' : 'Ainda não'} />
      {g.tem_equipamento ? (
        <>
          <Botao titulo="Link do instalador" icone="download-outline" variante="secundario" desativado={!g.instalador_publicado} carregando={instalador.isPending} onPress={() => void pedirInstalador()} />
          {!g.instalador_publicado ? (
            <Texto variante="legenda" tom="fraco">
              O instalador ainda não foi publicado neste portal.
            </Texto>
          ) : null}
          {instalador.isError ? (
            <Texto variante="legenda" tom="perigo">
              {mensagemDoErro(instalador.error)}
            </Texto>
          ) : instalador.data ? (
            <View className="gap-2">
              <Texto variante="legenda" style={{ color: estado.sucesso }}>
                {instalador.data.mensagem}
              </Texto>
              <View className="flex-row flex-wrap gap-2">
                <Botao titulo={copiado === 'link' ? 'Copiado' : 'Copiar link'} icone="copy-outline" tamanho="sm" variante="secundario" onPress={() => void copiar(instalador.data.link, 'link')} />
                <Botao
                  titulo="Enviar"
                  icone="share-outline"
                  tamanho="sm"
                  variante="secundario"
                  onPress={() => void Share.share({ message: `Instalador das câmeras de ${instalador.data.loja} (vale 1 hora): ${instalador.data.link}` })}
                />
              </View>
            </View>
          ) : null}
        </>
      ) : null}
      <Botao titulo="Gerar token novo" icone="refresh-outline" variante="perigo" carregando={token.isPending} onPress={() => void pedirToken()} />
      {token.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(token.error)}
        </Texto>
      ) : token.data ? (
        <View className="gap-2">
          <Texto variante="legenda" style={{ color: estado.sucesso }}>
            {token.data.mensagem}
          </Texto>
          <Texto selectable variante="corpoForte">
            {token.data.token}
          </Texto>
          <Botao titulo={copiado === 'token' ? 'Copiado' : 'Copiar token'} icone="copy-outline" tamanho="sm" variante="secundario" onPress={() => void copiar(token.data.token, 'token')} />
        </View>
      ) : null}
    </Secao>
  );
}

const UPLOAD: Record<string, string> = { OK: 'Configurado', SEM_SUPORTE: 'Não tem', DISPONIVEL: 'Tem (direta desligada)' };

/**
 * Conexão automática pela API Intelbras (cameras/views.py gravador_conectar_api, templates/cameras/gravador_form.html
 * #conexao-api): o agente da loja (3.2+) fala com o gravador, lê o modelo e as câmeras e, com a conexão direta
 * ligada, configura o envio sozinho. O pedido vale no próximo sinal do agente (cerca de 1 minuto).
 */
function ConexaoApi({ g }: { g: Gravador }) {
  const pedir = useConectarApi(g.id);
  const c = g.conexao_api;
  if (!c) return null;
  const r = c.resultado;
  const selo = c.esperando
    ? { texto: 'Esperando o agente', cor: estado.alerta }
    : r?.erro
      ? { texto: 'Não conectou', cor: estado.perigo }
      : c.lido_em
        ? { texto: 'Conectado', cor: estado.sucesso }
        : null;

  async function conectar() {
    const ok = await confirmar(
      c?.lido_em ? 'Conectar de novo?' : 'Conectar automaticamente?',
      `O agente de ${g.loja} lê o gravador (modelo e câmeras) e, com a conexão direta ligada, configura o envio. Vale no próximo sinal do agente.`,
      'Conectar',
      false,
    );
    if (ok) pedir.mutate();
  }

  return (
    <Secao icone="sparkles-outline" titulo="Conexão automática (API Intelbras)" cor={estado.info}>
      <Texto variante="legenda" tom="suave">
        O agente da loja fala com o gravador pela API da Intelbras: lê o modelo e as câmeras (com os nomes) e, com a conexão direta ligada, configura o envio sozinho. Ninguém precisa abrir o gravador.
      </Texto>
      {selo ? <LinhaValor rotulo="Situação" valor={selo.texto} cor={selo.cor} destaque /> : null}
      {!c.versao_ok ? (
        <Faixa
          cor={estado.info}
          icone="information-circle-outline"
          texto={`O agente desta loja é a versão ${g.versao_agente || '—'}; a conexão automática vem a partir da ${c.versao_minima}. Atualize (ou reinstale) o agente da loja para ela funcionar.`}
        />
      ) : null}
      {c.esperando && c.pedido_em ? (
        <Faixa cor={estado.alerta} icone="hourglass-outline" texto={`Pedido feito às ${dataHora(c.pedido_em)}. O agente responde no próximo sinal (cerca de 1 minuto); puxe a tela para atualizar.`} />
      ) : null}
      {r ? (
        <>
          <LinhaValor rotulo="Gravador" valor={r.modelo || '—'} />
          <LinhaValor rotulo="Câmeras lidas" valor={String(r.canais.length)} />
          <LinhaValor
            rotulo="Envio (Upload HTTP)"
            valor={r.erro ? '—' : (UPLOAD[r.upload_estado ?? ''] ?? '—')}
            cor={r.erro || r.upload_estado === 'SEM_SUPORTE' ? estado.alerta : undefined}
          />
          {r.erro ? (
            <Faixa cor={estado.perigo} icone="warning-outline" texto={r.erro} />
          ) : (
            <Texto variante="legenda" tom="suave">
              {[
                `Lido em ${c.lido_em ? dataHora(c.lido_em) : '—'}`,
                r.serial ? `serial ${r.serial}` : '',
                r.firmware ? `firmware ${r.firmware}` : '',
              ]
                .filter(Boolean)
                .join(' · ') +
                '.' +
                (r.upload_mensagem ? ` ${r.upload_mensagem}` : '') +
                (r.canais.length ? ` Câmeras: ${r.canais.map((x) => (x.nome ? `${x.numero} ${x.nome}` : String(x.numero))).join(', ')}.` : '')}
            </Texto>
          )}
        </>
      ) : null}
      <Botao
        titulo={c.lido_em ? 'Conectar de novo' : 'Conectar automaticamente'}
        icone="flash-outline"
        variante="secundario"
        desativado={!c.pode_pedir}
        carregando={pedir.isPending}
        onPress={() => void conectar()}
      />
      {!c.pode_pedir ? (
        <Texto variante="legenda" tom="fraco">
          Falta o IP do gravador na loja.
        </Texto>
      ) : null}
      {pedir.isSuccess ? (
        <Faixa
          cor={pedir.data.avisos?.length ? estado.alerta : estado.sucesso}
          icone={pedir.data.avisos?.length ? 'information-circle-outline' : 'checkmark-circle-outline'}
          texto={[pedir.data.mensagem, ...(pedir.data.avisos ?? [])].join(' ')}
        />
      ) : null}
      {pedir.isError ? <Faixa cor={estado.perigo} icone="alert-circle-outline" texto={mensagemDoErro(pedir.error)} /> : null}
    </Secao>
  );
}

/**
 * Conexão direta Intelbras (cameras/views.py gravador_conexao_direta): o gravador manda evento + foto para o
 * portal sozinho, sem computador na loja. Vídeo ao vivo e clipe continuam precisando do agente.
 */
function ConexaoDireta({ g }: { g: Gravador }) {
  const acao = useConexaoDireta(g.id);
  const c = g.conexao_direta;
  const [copiado, setCopiado] = useState<string | null>(null);

  async function pedir(qual: 'ligar' | 'trocar' | 'desligar') {
    const textos = {
      ligar: ['Ligar a conexão direta?', `Sai uma chave para o gravador de ${g.loja} mandar os eventos direto ao portal.`, 'Ligar', false],
      trocar: ['Trocar a chave?', 'O endereço antigo para de valer na hora: o gravador precisa ser configurado de novo.', 'Trocar chave', true],
      desligar: ['Desligar a conexão direta?', 'O portal deixa de aceitar os envios deste gravador.', 'Desligar', true],
    } as const;
    const [titulo, texto, botao, perigo] = textos[qual];
    if (await confirmar(titulo, texto, botao, perigo)) acao.mutate(qual);
  }

  async function copiar(texto: string, qual: string) {
    await Clipboard.setStringAsync(texto);
    setCopiado(qual);
  }

  return (
    <Secao icone="flash-outline" titulo="Conexão direta Intelbras" cor={estado.info}>
      {c.ligada ? (
        <>
          <LinhaValor rotulo="Situação" valor={c.ultimo_envio_em ? (c.recente ? 'Recebendo' : 'Sem envio nas últimas 24 h') : 'Ligada, aguardando o 1º envio'} />
          <LinhaValor rotulo="Último envio" valor={c.ultimo_envio_em ? `${dataHora(c.ultimo_envio_em)} (${tempoRelativo(c.ultimo_envio_em)})` : '—'} />
          <LinhaValor rotulo="Envios" valor={String(c.envios)} />
          {c.ultimo_evento ? <LinhaValor rotulo="Último evento" valor={c.ultimo_evento} /> : null}
          {!c.envios ? (
            <Faixa
              cor={estado.alerta}
              icone="warning-outline"
              texto="Nada chegou ainda? O gravador precisa ter o menu Upload Automático (ou Upload HTTP). Alguns modelos não têm — o MHDX 1108 do Escritório, por exemplo — e nesses a conexão direta não funciona: use o agente. Confira também se o HTTPS está ligado na porta 443 (sem HTTPS não chega: o portal redireciona a porta 80) e se o gravador está no IP de cima."
            />
          ) : null}
          <Texto variante="legenda" tom="suave">
            No gravador (Upload HTTP), use o servidor, a porta 443 (só HTTPS) e o caminho abaixo. Ou abra o link de configuração num navegador conectado à rede da loja.
          </Texto>
          <LinhaValor rotulo="Servidor" valor={c.servidor} />
          {c.caminho ? (
            <Texto selectable variante="legenda">
              {c.caminho}
            </Texto>
          ) : null}
          <View className="flex-row flex-wrap gap-2">
            {c.caminho ? <Botao titulo={copiado === 'caminho' ? 'Copiado' : 'Copiar caminho'} icone="copy-outline" tamanho="sm" variante="secundario" larguraTotal={false} onPress={() => void copiar(c.caminho ?? '', 'caminho')} /> : null}
            {c.link_configuracao ? (
              <Botao titulo={copiado === 'link' ? 'Copiado' : 'Copiar link de configuração'} icone="link-outline" tamanho="sm" variante="secundario" larguraTotal={false} onPress={() => void copiar(c.link_configuracao ?? '', 'link')} />
            ) : null}
            {c.link_configuracao ? (
              <Botao
                titulo="Enviar"
                icone="share-outline"
                tamanho="sm"
                variante="secundario"
                larguraTotal={false}
                onPress={() => void Share.share({ message: `Configurar o gravador de ${g.loja} (abra na rede da loja): ${c.link_configuracao}` })}
              />
            ) : null}
          </View>
          <Texto variante="legenda" tom="fraco">
            {`Eventos enviados: ${c.eventos.join(', ')}`}
          </Texto>
          <View className="flex-row gap-2">
            <Botao titulo="Trocar chave" icone="refresh-outline" variante="secundario" tamanho="sm" larguraTotal={false} style={{ flex: 1 }} carregando={acao.isPending && acao.variables === 'trocar'} onPress={() => void pedir('trocar')} />
            <Botao titulo="Desligar" icone="power-outline" variante="perigo" tamanho="sm" larguraTotal={false} style={{ flex: 1 }} carregando={acao.isPending && acao.variables === 'desligar'} onPress={() => void pedir('desligar')} />
          </View>
        </>
      ) : (
        <>
          <Texto variante="legenda" tom="suave">
            O gravador manda evento e foto direto ao portal: sem computador na loja e sem abrir porta. Vídeo ao vivo e clipe continuam pelo agente.
          </Texto>
          <Botao titulo="Ligar conexão direta" icone="flash" carregando={acao.isPending} onPress={() => void pedir('ligar')} />
        </>
      )}
      {acao.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(acao.error)}
        </Texto>
      ) : null}
    </Secao>
  );
}
