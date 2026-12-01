/**
 * Ficha da venda de fibra (o /fibras/<id>/ da web): dados, o "Por quê", Esteira Vivo, cruzamento, e as ações
 * — status à mão com o retorno da Ilha, agendamento à mão, "voltar a seguir a Esteira", ORDEM à mão (quem tem a
 * Validação), tratativa para a Ilha e chat. O que é posto à mão trava contra a Esteira e o sync (a web avisa igual).
 */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Aviso, CampoDataBr, COR_FIBRAS, Dado, dataBr, Escolha, irPara, isoDeBr, Secao, SeloCategoria } from '@/components/modulos/fibras/pecas';
import { Botao, Campo, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoVenda, useVendaFibra } from '@/hooks/modulos/fibras';
import { mensagemDoErro } from '@/services/api';
import { type FichaFibra, fibras, type RespostaVenda } from '@/services/modulos/fibras';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

export default function VendaFibra() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const pk = Number(id) || 0;
  const venda = useVendaFibra(pk);
  const f = venda.data;

  return (
    <TelaModulo
      titulo={f ? f.cliente || `Venda ${f.venda}` : 'Venda'}
      subtitulo={f ? `Venda ${f.venda}` : undefined}
      esqueleto="detalhe"
      carregando={venda.isPending}
      erro={venda.isError && !f ? venda.error : undefined}
      aoAtualizar={() => void venda.refetch()}
      atualizando={venda.isRefetching}>
      {f ? <Ficha f={f} /> : null}
    </TelaModulo>
  );
}

function Ficha({ f }: { f: FichaFibra }) {
  const acao = useAcaoVenda(f.id);

  async function fazer(chamar: () => Promise<RespostaVenda>, depois?: () => void) {
    try {
      const r = await acao.mutateAsync(chamar);
      depois?.();
      if (r.mensagem) Alert.alert('Pronto', r.mensagem);
    } catch (e) {
      Alert.alert('Não deu certo', mensagemDoErro(e));
    }
  }

  return (
    <>
      <View className="flex-row flex-wrap items-center gap-2">
        <SeloCategoria venda={f} />
        {f.status_manual ? <Selo texto="Status à mão" cor={COR_FIBRAS} /> : null}
        {f.b2b ? <Selo texto="B2B" cor="#9333EA" ponto={false} /> : null}
        {f.nova_resposta ? <Selo texto="Nova resposta" cor="#4F46E5" /> : null}
      </View>

      {f.pendente_antigo ? (
        <Aviso cor="#B45309" icone="warning-outline" texto={'"Pendente" saiu: reclassifique em um dos pendentes (agendamento, retenção, instalação, enriquecimento ou técnica).'} />
      ) : null}

      <Secao titulo="Por quê" icone="help-circle-outline">
        <Texto variante="corpo">{f.porque}</Texto>
        {f.porque_detalhes.map((d, i) => (
          <Texto key={i} variante="legenda" tom="suave">
            {`• ${d}`}
          </Texto>
        ))}
      </Secao>

      <Secao titulo="Venda" icone="receipt-outline">
        <Dado rotulo="Valor" valor={reais(f.valor)} />
        <Dado rotulo="Plano" valor={f.plano} />
        <Dado rotulo="CPF / CNPJ" valor={f.cpf_formatado || f.cpf} mono />
        <Dado rotulo="Nº de acesso" valor={f.acesso} mono />
        <Dado rotulo="Endereço" valor={f.endereco} />
        <Dado rotulo="Vendedor" valor={f.vendedor} />
        <Dado rotulo="PDV" valor={f.pdv} />
        <Dado rotulo="Data da venda" valor={dataBr(f.data)} />
        <Dado rotulo="Pilar / serviço" valor={[f.pilar, f.servico_tecnico].filter(Boolean).join(' · ')} />
        <Dado rotulo="Protocolo" valor={f.protocolo} mono />
      </Secao>

      <Secao titulo="Esteira Vivo" icone="git-network-outline">
        <Dado rotulo="ORDEM vinculada" valor={f.ordem || '—'} mono />
        {f.ordem_manual ? <Dado rotulo="ORDEM vinculada à mão" valor={f.ordem_manual} mono /> : null}
        <Dado rotulo="Status na Esteira" valor={f.status_esteira_bruto} />
        <Dado rotulo="Etapa de instalação" valor={f.etapa_instalacao} />
        <Dado rotulo="SLA da agenda" valor={f.sla_agenda} />
        <Dado rotulo="Motivo" valor={f.motivo_esteira} />
        <Dado rotulo="Assertividade" valor={f.assertividade} />
        <Dado rotulo="Cruzamento" valor={[f.cruzamento.status, f.cruzamento.metodo].filter(Boolean).join(' · ')} />
        <Dado rotulo="Conferência de endereço" valor={f.cruzamento.endereco ? `${f.cruzamento.endereco}${f.detalhe_endereco ? ` — ${f.detalhe_endereco}` : ''}` : ''} />
        <Dado rotulo="Comentário" valor={f.cruzamento.comentario} />
        <Dado rotulo="Última Esteira com a venda" valor={dataHora(f.ultima_esteira)} />
        {f.pode.validacao ? <Botao titulo="ORDEM à mão / sugestões" icone="link-outline" variante="secundario" tamanho="sm" onPress={() => irPara('/modulo/fibras/ordem/[id]', { id: String(f.id) })} /> : null}
      </Secao>

      {f.pode.status ? <EditarStatus f={f} ocupado={acao.isPending} fazer={fazer} /> : <SoLeitura f={f} />}
      {f.pode.status ? <EditarAgendamento f={f} ocupado={acao.isPending} fazer={fazer} /> : null}

      {f.pode.tratativa ? <Tratativa f={f} ocupado={acao.isPending} fazer={fazer} /> : null}

      {f.historico.length ? (
        <Secao titulo="Histórico" icone="time-outline">
          {f.historico.map((h) => (
            <View key={h.id} style={{ paddingVertical: 6, gap: 2 }}>
              <Texto variante="corpoForte">{h.de && h.de !== h.para ? `${h.de_rotulo} → ${h.para_rotulo}` : h.para_rotulo}</Texto>
              {h.retorno ? (
                <Texto variante="legenda" tom="suave">
                  {h.retorno}
                </Texto>
              ) : null}
              <Texto variante="legenda" tom="fraco">
                {[h.por, dataHora(h.em)].filter(Boolean).join(' · ')}
              </Texto>
            </View>
          ))}
        </Secao>
      ) : null}
    </>
  );
}

type Fazer = (chamar: () => Promise<RespostaVenda>, depois?: () => void) => Promise<void>;

function SoLeitura({ f }: { f: FichaFibra }) {
  return (
    <Secao titulo="Status e agendamento" icone="flag-outline">
      <Dado rotulo="Status" valor={f.status_rotulo} />
      <Dado rotulo="Retorno da Ilha" valor={f.retorno} />
      <Dado rotulo="Agendamento" valor={dataBr(f.agendamento) || '—'} />
    </Secao>
  );
}

function EditarStatus({ f, ocupado, fazer }: { f: FichaFibra; ocupado: boolean; fazer: Fazer }) {
  const [novo, setNovo] = useState(f.status === 'pendente' ? '' : f.status);
  const [retorno, setRetorno] = useState(f.retorno);
  return (
    <Secao titulo="Status (à mão)" icone="flag-outline">
      {f.status_manual ? (
        <Aviso
          cor={COR_FIBRAS}
          icone="hand-left-outline"
          texto={`Status posto à mão${f.status_manual_por ? ` por ${f.status_manual_por}` : ''}${f.status_manual_em ? ` em ${dataHora(f.status_manual_em)}` : ''}: a Esteira e o Vivo GO não trocam.${f.status_esteira && f.status_esteira !== f.status ? ` A Esteira diz "${f.status_esteira_bruto}" (seria ${f.status_esteira_rotulo}).` : ''}`}
        />
      ) : (
        <Texto variante="legenda" tom="fraco">
          Mudar aqui vira status à mão: a importação da Esteira e o sync do Vivo GO não trocam mais.
        </Texto>
      )}
      <Escolha opcoes={f.status_escolha} valor={novo} aoMudar={setNovo} />
      <Campo rotulo="Retorno da Ilha" value={retorno} onChangeText={setRetorno} multiline placeholder="Retorno para o vendedor (opcional)" />
      <Botao
        titulo="Salvar status"
        icone="checkmark-outline"
        carregando={ocupado}
        desativado={!novo || (novo === f.status && retorno === f.retorno)}
        onPress={() => void fazer(() => fibras.mudarStatus(f.id, novo, retorno))}
      />
      {f.status_manual ? (
        <Botao titulo="Voltar a seguir a Esteira" icone="refresh-outline" variante="secundario" tamanho="sm" desativado={ocupado} onPress={() => void fazer(() => fibras.seguirEsteira(f.id, 'status'))} />
      ) : null}
    </Secao>
  );
}

function EditarAgendamento({ f, ocupado, fazer }: { f: FichaFibra; ocupado: boolean; fazer: Fazer }) {
  const [valor, setValor] = useState(dataBr(f.agendamento));
  const iso = isoDeBr(valor);
  const invalida = Boolean(valor) && !iso;
  return (
    <Secao titulo="Agendamento (à mão)" icone="calendar-outline">
      {f.agendamento_manual ? (
        <Aviso
          cor={COR_FIBRAS}
          icone="hand-left-outline"
          texto={`Agendamento posto à mão${f.agendamento_manual_por ? ` por ${f.agendamento_manual_por}` : ''}${f.agendamento_manual_em ? ` em ${dataHora(f.agendamento_manual_em)}` : ''}: a Esteira não troca.${f.tem_esteira ? ` A Esteira diz: ${dataBr(f.agendamento_esteira) || 'sem data'}.` : ''}`}
        />
      ) : null}
      <CampoDataBr rotulo="Data de agendamento" valor={valor} aoMudar={setValor} erro={invalida ? 'Data incompleta.' : null} ajuda="Vazio limpa a data." />
      <Botao
        titulo="Salvar agendamento"
        icone="checkmark-outline"
        carregando={ocupado}
        desativado={invalida || (iso || null) === (f.agendamento || null)}
        onPress={() => void fazer(() => fibras.mudarAgendamento(f.id, iso))}
      />
      {f.agendamento_manual ? (
        <Botao titulo="Voltar a seguir a Esteira" icone="refresh-outline" variante="secundario" tamanho="sm" desativado={ocupado} onPress={() => void fazer(() => fibras.seguirEsteira(f.id, 'agendamento'), () => setValor(''))} />
      ) : null}
    </Secao>
  );
}

function Tratativa({ f, ocupado, fazer }: { f: FichaFibra; ocupado: boolean; fazer: Fazer }) {
  const [obs, setObs] = useState('');
  return (
    <Secao titulo="Tratativas com a Ilha" icone="chatbubbles-outline">
      {f.incidentes.map((i) => (
        <View key={i.id} style={{ paddingVertical: 6, gap: 2 }}>
          <View className="flex-row items-center gap-2">
            <Selo texto={i.status_rotulo} cor={i.status === 'resolvido' ? estado.sucesso : i.status === 'em_tratativa' ? estado.info : estado.alerta} />
            {i.suporte ? <Selo texto="SUPORTE FIXA" cor="#6B7280" ponto={false} /> : null}
          </View>
          <Texto variante="corpo">{i.observacao}</Texto>
          {i.resposta ? (
            <Texto variante="legenda" tom="suave">
              {`Resposta${i.respondido_por ? ` de ${i.respondido_por}` : ''}: ${i.resposta}`}
            </Texto>
          ) : null}
          <Texto variante="legenda" tom="fraco">
            {[i.aberto_por, dataHora(i.aberto_em)].filter(Boolean).join(' · ')}
          </Texto>
        </View>
      ))}
      <Botao titulo="Chat reverso" icone="chatbubble-ellipses-outline" variante="secundario" tamanho="sm" onPress={() => irPara('/modulo/fibras/chat/[id]', { id: String(f.id) })} />
      <Campo rotulo="Abrir tratativa" value={obs} onChangeText={setObs} multiline placeholder="Descreva a observação para a Ilha" />
      <Botao
        titulo="Abrir tratativa"
        icone="send-outline"
        carregando={ocupado}
        desativado={!obs.trim()}
        onPress={() => void fazer(() => fibras.abrirIncidente(f.id, obs.trim()), () => setObs(''))}
      />
    </Secao>
  );
}
