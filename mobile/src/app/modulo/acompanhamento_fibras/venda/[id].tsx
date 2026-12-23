/**
 * Ficha da venda no Acompanhamento de Fibras (o painel que abre ao tocar no cartão na web): venda,
 * instalação, os suportes desta venda (com o chat) e o histórico de status. "Tratar Fibra" abre um suporte
 * SUPORTE FIXA para a Ilha com os dados da venda; se já houver um aberto, não duplica e leva ao chat dele.
 */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { corDoStatus, Dado, Faixa, irParaChat, Secao } from '@/components/modulos/acompanhamento_fibras/pecas';
import { Botao, Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useFichaFibra, useObservarFibra, useTratarFibra } from '@/hooks/modulos/acompanhamento_fibras';
import { mensagemDoErro } from '@/services/api';

export default function FichaFibra() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const pk = Number(id) || 0;
  const ficha = useFichaFibra(pk);
  const tratar = useTratarFibra(pk);
  const observar = useObservarFibra(pk);
  const [observacao, setObservacao] = useState('');
  const [tratando, setTratando] = useState(false);
  const [descricao, setDescricao] = useState('');
  const d = ficha.data;
  const f = d?.fibra;
  const aberta = d?.tratativas.find((t) => t.aberto && t.chat_id);

  function enviar() {
    tratar.mutate(descricao.trim(), {
      onSuccess: (r) => {
        setTratando(false);
        setDescricao('');
        const botoes = r.chat_id ? [{ text: 'Fechar', style: 'cancel' as const }, { text: 'Abrir o chat', onPress: () => irParaChat(pk, r.chat_id!) }] : undefined;
        Alert.alert(r.ja_aberto ? 'Já tem suporte aberto' : 'Suporte aberto', r.mensagem + (r.posicao ? ` Posição na fila: ${r.posicao}.` : ''), botoes);
      },
      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
    });
  }

  function salvarObservacao() {
    observar.mutate(observacao.trim(), {
      onSuccess: () => setObservacao(''),
      onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)),
    });
  }

  return (
    <TelaModulo
      titulo={f ? f.cliente || 'Cliente sem nome' : 'Venda'}
      subtitulo={f ? `Venda ${f.venda}` : 'Acompanhamento de Fibras'}
      esqueleto="detalhe"
      carregando={ficha.isPending}
      erro={ficha.isError && !d ? ficha.error : undefined}
      aoAtualizar={() => void ficha.refetch()}
      atualizando={ficha.isRefetching}>
      {d && f ? (
        <>
          <Selo texto={f.status_rotulo} cor={corDoStatus(f.status)} />

          {/* Tratar Fibra */}
          {tratando ? (
            <Cartao style={{ padding: 14, gap: 12 }}>
              <Texto variante="corpo" style={{ fontWeight: '600' }}>
                Tratar Fibra
              </Texto>
              <Texto variante="legenda" tom="suave">
                Abre um suporte SUPORTE FIXA para a Ilha com os dados desta venda. Conte o que precisa ser resolvido:
              </Texto>
              <Campo
                value={descricao}
                onChangeText={setDescricao}
                multiline
                maxLength={2000}
                placeholder="Ex.: cliente sem técnico na data agendada, pediu reagendamento para sábado…"
              />
              <View className="flex-row gap-2">
                <Botao titulo="Cancelar" variante="secundario" style={{ flex: 1 }} larguraTotal={false} onPress={() => setTratando(false)} desativado={tratar.isPending} />
                <Botao titulo="Abrir suporte" icone="paper-plane-outline" style={{ flex: 1 }} larguraTotal={false} carregando={tratar.isPending} onPress={enviar} />
              </View>
            </Cartao>
          ) : aberta ? (
            <View className="gap-2">
              <Faixa cor={estado.info} icone="headset-outline" texto={`Esta venda já tem um suporte aberto (protocolo ${aberta.protocolo || '—'}).`} />
              <Botao titulo="Abrir o chat do suporte" icone="chatbubbles-outline" onPress={() => irParaChat(pk, aberta.chat_id!)} />
            </View>
          ) : (
            <Botao titulo="Tratar Fibra" icone="headset-outline" onPress={() => setTratando(true)} />
          )}

          <Secao titulo="Venda">
            <Dado rotulo="Número da venda" valor={f.venda} />
            <Dado rotulo="Protocolo" valor={f.protocolo} />
            <Dado rotulo="CPF / CNPJ" valor={f.cpf} />
            <Dado rotulo="Número de acesso" valor={f.acesso} />
            <Dado rotulo="Plano" valor={f.plano} />
            <Dado rotulo="Valor" valor={f.valor ? `R$ ${f.valor}` : ''} />
            <Dado rotulo="Data da venda" valor={f.data_venda} />
            <Dado rotulo="Loja" valor={f.loja} />
            <Dado rotulo="Vendedor" valor={f.vendedor} />
            <Dado rotulo="Endereço" valor={f.endereco} />
          </Secao>

          <Secao titulo="Instalação">
            <Dado rotulo="Status" valor={f.status_rotulo} />
            <Dado rotulo="Agendamento" valor={f.agendamento} />
            {f.etapa ? <Dado rotulo="Etapa" valor={f.etapa} /> : null}
            {f.sla ? <Dado rotulo="SLA da agenda" valor={f.sla} /> : null}
            {f.motivo ? <Dado rotulo="Motivo" valor={f.motivo} /> : null}
            <Dado rotulo="Retorno da Ilha" valor={f.retorno} />
            <Dado rotulo="Atualizado em" valor={f.atualizado} />
          </Secao>

          <Secao titulo="Observações">
            <View style={{ gap: 10, paddingVertical: 8 }}>
              <Campo value={observacao} onChangeText={setObservacao} multiline maxLength={2000} placeholder="Escreva uma observação sobre esta venda…" />
              <Botao titulo="Salvar observação" icone="checkmark" carregando={observar.isPending} desativado={!observacao.trim()} onPress={salvarObservacao} />
            </View>
            {(d.observacoes ?? []).map((o, i) => (
              <View key={`${o.quando}-${i}`} style={{ paddingVertical: 8, gap: 2 }}>
                <Texto variante="legenda" tom="fraco">
                  {[o.por, o.quando].filter(Boolean).join(' · ')}
                </Texto>
                <Texto variante="corpo">{o.texto}</Texto>
              </View>
            ))}
          </Secao>

          {d.tratativas.length ? (
            <Secao titulo="Suportes desta venda">
              {d.tratativas.map((t, i) => (
                <View key={`${t.chat_id ?? 'x'}-${i}`} style={{ paddingVertical: 8, gap: 4 }}>
                  <Texto variante="corpo">
                    <Texto variante="corpo" style={{ fontWeight: '600' }}>
                      {t.protocolo || '—'}
                    </Texto>
                    {` · ${t.status}`}
                  </Texto>
                  <Texto variante="legenda" tom="fraco">
                    {[t.por, t.quando].filter(Boolean).join(' · ')}
                  </Texto>
                  {t.descricao ? (
                    <Texto variante="legenda" tom="suave">
                      {t.descricao}
                    </Texto>
                  ) : null}
                  {t.aberto && t.chat_id ? (
                    <Botao titulo="Abrir o chat" icone="chatbubbles-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => irParaChat(pk, t.chat_id!)} />
                  ) : null}
                </View>
              ))}
            </Secao>
          ) : null}

          {d.historico.length ? (
            <Secao titulo="Histórico de status">
              {d.historico.map((h, i) => (
                <View key={`${h.quando}-${i}`} style={{ flexDirection: 'row', gap: 10, paddingVertical: 6 }}>
                  <View style={{ width: 8, height: 8, borderRadius: 4, marginTop: 7, backgroundColor: corDoStatus(h.para_chave) }} />
                  <View style={{ flex: 1, gap: 2 }}>
                    <Texto variante="corpo" style={{ fontWeight: '600' }}>
                      {h.para}
                    </Texto>
                    <Texto variante="legenda" tom="fraco">
                      {`${h.quando} · antes: ${h.de}`}
                    </Texto>
                    {h.retorno ? (
                      <Texto variante="legenda" tom="suave">
                        {h.retorno}
                      </Texto>
                    ) : null}
                  </View>
                </View>
              ))}
            </Secao>
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
