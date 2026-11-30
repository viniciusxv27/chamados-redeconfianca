import * as DocumentPicker from 'expo-document-picker';
import { useState } from 'react';
import { View } from 'react-native';

import { COR_SITUACAO, confirmar, Faixa, Interruptor, irParaGravador, Secao, SeloSituacao } from '@/components/modulos/cameras/pecas';
import { LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { Botao, BotaoIcone, Campo, Cartao, Entrada, Icone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useConfiguracaoCameras, useImportarPlanilha, useSalvarConfiguracao } from '@/hooks/modulos/cameras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { Configuracao, GravadorLinha } from '@/services/modulos/cameras';
import { dataHora, tamanhoArquivo, tempoRelativo } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/**
 * A Configuração da web (/cameras/configuracao/): ligar/desligar o módulo, atualização automática do agente,
 * avisos, a planilha das lojas, o instalador e a lista das lojas (cada uma abre os ajustes, o token e o
 * instalador). O que muda o agente vale no próximo sinal da loja; tudo pede confirmação.
 */
export default function ConfiguracaoCameras() {
  const { data, isPending, error, refetch, isRefetching } = useConfiguracaoCameras();
  return (
    <TelaModulo
      titulo="Configuração"
      subtitulo="Câmeras das lojas"
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}
      direita={data ? <BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => abrirNoPortal(data.caminho_web)} /> : undefined}>
      {data ? <Conteudo c={data} /> : null}
    </TelaModulo>
  );
}

function Conteudo({ c }: { c: Configuracao }) {
  const salvar = useSalvarConfiguracao();
  const importar = useImportarPlanilha();

  async function ligar(ativo: boolean) {
    const ok = await confirmar(
      ativo ? 'Ligar o módulo?' : 'Desligar o módulo?',
      ativo ? 'As lojas com agente começam a mandar imagem e alerta.' : 'As lojas param de mandar imagem e alerta (e o agente deixa de receber a senha das câmeras).',
      ativo ? 'Ligar' : 'Desligar',
      !ativo,
    );
    if (ok) salvar.mutate({ bloco: 'modulo', ativo });
  }

  async function atualizacao(valor: boolean) {
    const ok = await confirmar(
      valor ? 'Ligar a atualização automática?' : 'Desligar a atualização automática?',
      valor ? 'As lojas com agente 3.1 ou mais novo instalam sozinhas a versão publicada.' : 'Os agentes ficam na versão em que estão até alguém reinstalar.',
      valor ? 'Ligar' : 'Desligar',
    );
    if (ok) salvar.mutate({ bloco: 'atualizacao', atualizar_agentes: valor });
  }

  async function escolherPlanilha() {
    const r = await DocumentPicker.getDocumentAsync({
      copyToCacheDirectory: true,
      type: ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'application/vnd.ms-excel', '*/*'],
    });
    if (r.canceled || !r.assets?.length) return;
    const a = r.assets[0];
    const ok = await confirmar('Importar a planilha?', `${a.name}: as lojas são atualizadas pelo nome (Loja, Coordenados, app, Login, Serial, Senha). A senha entra cifrada.`, 'Importar');
    if (ok) importar.mutate({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
  }

  return (
    <>
      {salvar.isError ? <Faixa icone="alert-circle-outline" cor={estado.perigo} texto={mensagemDoErro(salvar.error)} /> : null}
      {salvar.data ? (
        <Faixa icone="checkmark-circle-outline" cor={estado.sucesso} texto={[salvar.data.mensagem, ...(salvar.data.avisos ?? [])].join(' ')} />
      ) : null}

      <Secao icone="power-outline" titulo="Módulo" cor={c.ativo ? estado.sucesso : estado.alerta}>
        <Interruptor
          rotulo={c.ativo ? 'Ligado' : 'Desligado'}
          ajuda="Receber imagens e alertas das lojas."
          valor={c.ativo}
          aoMudar={(v) => void ligar(v)}
          desativado={salvar.isPending}
        />
        {c.alterado_por ? (
          <Texto variante="legenda" tom="fraco">
            Alterado por {c.alterado_por}
            {c.alterado_em ? ` em ${dataHora(c.alterado_em)}` : ''}
          </Texto>
        ) : null}
        <Interruptor
          rotulo="Atualizar o agente sozinho"
          ajuda="Lojas com agente 3.1 ou mais novo instalam a versão publicada."
          valor={c.atualizar_agentes}
          aoMudar={(v) => void atualizacao(v)}
          desativado={salvar.isPending}
        />
      </Secao>

      <Avisos c={c} />

      <Secao icone="download-outline" titulo="Instalador do agente">
        {c.instalador.publicado ? (
          <>
            <LinhaValor rotulo="Versão" valor={c.instalador.versao ?? '—'} />
            {c.instalador.em ? <LinhaValor rotulo="Publicado" valor={dataHora(c.instalador.em)} /> : null}
            {c.instalador.tamanho ? <LinhaValor rotulo="Tamanho" valor={tamanhoArquivo(c.instalador.tamanho)} /> : null}
            <Texto variante="legenda" tom="fraco">
              O mesmo instalador serve para todas as lojas: o código da loja vai no nome do arquivo. Abra a loja abaixo para pegar o link dela.
            </Texto>
          </>
        ) : (
          <Texto variante="legenda" tom="suave">
            O instalador ainda não foi publicado neste portal.
          </Texto>
        )}
      </Secao>

      <Secao icone="document-attach-outline" titulo="Planilha das lojas">
        <Texto variante="legenda" tom="suave">
          Colunas: Loja, Coordenados, app, Login, Serial e Senha. Atualiza pela loja; loja nova ganha 4 câmeras.
        </Texto>
        <Botao titulo="Importar planilha (.xlsx)" icone="cloud-upload-outline" variante="secundario" carregando={importar.isPending} onPress={() => void escolherPlanilha()} />
        {importar.isError ? (
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(importar.error)}
          </Texto>
        ) : importar.data ? (
          <Texto variante="legenda" style={{ color: estado.sucesso }}>
            {importar.data.mensagem}
          </Texto>
        ) : null}
      </Secao>

      <Texto variante="rotulo" tom="fraco" className="mt-1">
        Lojas ({c.gravadores.length})
      </Texto>
      {c.gravadores.map((g, i) => (
        <Entrada key={g.id} indice={i < 10 ? i : 0}>
          <LinhaGravador g={g} />
        </Entrada>
      ))}

      {c.acessos.length ? (
        <Secao icone="finger-print-outline" titulo="Quem olhou (últimos 30)">
          {c.acessos.map((a, i) => (
            <LinhaValor key={i} rotulo={`${a.quem ?? '—'} · ${a.acao.replace(/_/g, ' ')}${a.loja ? ` · ${a.loja}` : ''}`} valor={tempoRelativo(a.em)} />
          ))}
        </Secao>
      ) : null}
    </>
  );
}

/** Avisos (cameras/views.py configuracao bloco "avisos"): WhatsApp por prioridade e loja sem contato. */
function Avisos({ c }: { c: Configuracao }) {
  const salvar = useSalvarConfiguracao();
  const [whatsapp, setWhatsapp] = useState(c.avisos.whatsapp);
  const [destino, setDestino] = useState(c.avisos.destino);
  const [prioridade, setPrioridade] = useState(String(c.avisos.prioridade));
  const [offline, setOffline] = useState(c.avisos.offline);
  const [minutos, setMinutos] = useState(String(c.avisos.offline_minutos));

  async function gravar() {
    const ok = await confirmar('Salvar os avisos?', whatsapp || offline ? 'Os avisos ligados passam a valer a partir do próximo alerta ou sinal das lojas.' : 'Os avisos ficam desligados.', 'Salvar');
    if (ok) {
      salvar.mutate({ bloco: 'avisos', aviso_whatsapp: whatsapp, aviso_destino: destino, aviso_prioridade: prioridade, aviso_offline: offline, aviso_offline_minutos: minutos });
    }
  }

  return (
    <Secao icone="notifications-outline" titulo="Avisos">
      <Interruptor rotulo="Avisar alerta importante no WhatsApp" valor={whatsapp} aoMudar={setWhatsapp} />
      <Campo rotulo="Avisar a partir da prioridade (0 a 100)" keyboardType="number-pad" value={prioridade} onChangeText={setPrioridade} />
      <Interruptor rotulo="Avisar loja sem contato" valor={offline} aoMudar={setOffline} />
      <Campo rotulo="Sem contato há (min)" keyboardType="number-pad" value={minutos} onChangeText={setMinutos} />
      <Campo rotulo="WhatsApp que recebe os avisos" placeholder="Número ou grupo" value={destino} onChangeText={setDestino} autoCapitalize="none" />
      <Botao titulo="Salvar avisos" icone="save-outline" carregando={salvar.isPending} onPress={() => void gravar()} />
      {salvar.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(salvar.error)}
        </Texto>
      ) : salvar.data ? (
        <Texto variante="legenda" style={{ color: estado.sucesso }}>
          {[salvar.data.mensagem, ...(salvar.data.avisos ?? [])].join(' ')}
        </Texto>
      ) : null}
    </Secao>
  );
}

function LinhaGravador({ g }: { g: GravadorLinha }) {
  const cores = useCores();
  return (
    <Cartao acessibilidade={`Ajustes da loja ${g.loja}`} onPress={() => irParaGravador(g.id)} style={{ padding: 14, gap: 6 }}>
      <View className="flex-row items-center gap-2">
        <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: COR_SITUACAO[g.situacao] }} />
        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
          {g.loja}
        </Texto>
        <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} />
      </View>
      <View className="flex-row flex-wrap items-center gap-2">
        <SeloSituacao situacao={g.situacao} rotulo={g.tem_equipamento ? (g.online ? 'Online' : g.ultimo_contato ? 'Sem contato' : 'Agente não instalado') : 'Sem gravador'} />
        <Texto variante="legenda" tom="fraco">
          {[g.cameras ? `${g.cameras} câmera(s)` : null, g.versao_agente ? `agente ${g.versao_agente}` : null, g.ultimo_contato ? tempoRelativo(g.ultimo_contato) : null]
            .filter(Boolean)
            .join(' · ')}
        </Texto>
      </View>
      {g.desatualizado ? (
        <Texto variante="legenda" style={{ color: estado.alerta }}>
          Agente desatualizado: reinstale ou ligue a atualização automática.
        </Texto>
      ) : null}
      {g.erro_agente ? (
        <Texto variante="legenda" tom="perigo" numberOfLines={2}>
          {g.erro_agente}
        </Texto>
      ) : null}
      {g.problemas.map((p, i) => (
        <Texto key={i} variante="legenda" style={{ color: p.nivel === 'erro' ? estado.perigo : estado.alerta }} numberOfLines={2}>
          {p.texto}
        </Texto>
      ))}
    </Cartao>
  );
}
