import * as Haptics from 'expo-haptics';
import { useState } from 'react';
import { Alert, Platform, ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { ItemDaEntrega } from '@/components/modulos/impulso/conectar';
import { Folha } from '@/components/modulos/impulso/form';
import { Avatar, Botao, BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useConferencia, useDecidirConclusao } from '@/hooks/modulos/impulso';
import { mensagemDoErro } from '@/services/api';
import type { LinhaConferencia } from '@/services/modulos/impulso';
import { tempoRelativo } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const FILTROS = [
  { valor: 'PENDENTE', rotulo: 'Aguardando' },
  { valor: 'APROVADA', rotulo: 'Aprovadas' },
  { valor: 'RECUSADA', rotulo: 'Recusadas' },
];
const COR: Record<string, string> = { PENDENTE: estado.alerta, APROVADA: estado.sucesso, RECUSADA: estado.perigo };

/** Conferência do Conectar (/impulso/conectar/conferir/): quem fez e como fez; aprovar ou recusar com motivo. */
export default function ConferirConectar() {
  const [status, setStatus] = useState('PENDENTE');
  const { data, isPending, error, refetch, isRefetching } = useConferencia(status);
  const decidir = useDecidirConclusao();
  const [recusando, setRecusando] = useState<LinhaConferencia | null>(null);
  const [motivo, setMotivo] = useState('');

  function aprovar(l: LinhaConferencia) {
    decidir.mutate(
      { id: l.id, decisao: 'aprovar' },
      {
        onSuccess: () => {
          if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        },
        onError: (e) => Alert.alert('Não foi possível', mensagemDoErro(e)),
      },
    );
  }

  return (
    <TelaModulo
      titulo="Conferir entregas"
      subtitulo="Conectar"
      carregando={isPending}
      erro={data ? undefined : error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="open-outline" rotulo="Cobertura no portal" onPress={() => abrirNoPortal('/impulso/conectar/conferir/', 'Conferência')} />}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
        {FILTROS.map((f) => (
          <Chip key={f.valor} rotulo={`${f.rotulo}${data?.contagem[f.valor] != null ? `  ${data.contagem[f.valor]}` : ''}`} ativo={status === f.valor} onPress={() => setStatus(f.valor)} />
        ))}
      </ScrollView>
      {data ? (
        data.linhas.length ? (
          data.linhas.map((l) => (
            <Cartao key={l.id} style={{ padding: 16, gap: 10 }}>
              <View className="flex-row items-center gap-3">
                <Avatar nome={l.pessoa?.nome ?? '?'} foto={l.pessoa?.foto} tamanho={36} />
                <View className="flex-1">
                  <Texto variante="corpoForte" numberOfLines={1}>
                    {l.pessoa?.nome ?? '—'}
                  </Texto>
                  <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                    {[l.loja, l.quando ? tempoRelativo(l.quando) : null].filter(Boolean).join(' · ')}
                  </Texto>
                </View>
                <Selo texto={l.aprovacao_nome} cor={COR[l.aprovacao] ?? estado.info} />
              </View>
              <Texto variante="legenda" tom="suave">
                {`${l.conteudo.rotulo} · ${l.conteudo.titulo}${l.video_ok ? ' · vídeo assistido' : ''}`}
              </Texto>
              {l.itens.length ? (
                l.itens.map((i, n) => <ItemDaEntrega key={`${i.id ?? 'x'}-${n}`} item={i} />)
              ) : (
                <Texto variante="legenda" tom="fraco">
                  Sem itens anexados.
                </Texto>
              )}
              {l.relato_curso ? (
                <View className="gap-1" style={{ padding: 10, borderRadius: 10, backgroundColor: 'rgba(99, 102, 241, 0.08)' }}>
                  <Texto variante="legenda" style={{ color: '#4F46E5' }}>
                    {`Sobre o curso${l.relato_curso.nota_curso != null ? ` · nota ${l.relato_curso.nota_curso}/10` : ''}`}
                  </Texto>
                  <Texto variante="legenda" tom="suave">{`Aprendeu: ${l.relato_curso.aprendizado}`}</Texto>
                  {l.relato_curso.aplicacao ? <Texto variante="legenda" tom="suave">{`Vai implementar: ${l.relato_curso.aplicacao}`}</Texto> : null}
                </View>
              ) : null}
              {l.observacao ? (
                <Texto variante="legenda" tom={l.aprovacao === 'RECUSADA' ? 'perigo' : 'suave'}>
                  {`Observação: ${l.observacao}`}
                </Texto>
              ) : null}
              {l.decidida_por ? (
                <Texto variante="legenda" tom="fraco">
                  {`Conferido por ${l.decidida_por.nome}${l.decidida_em ? ` · ${tempoRelativo(l.decidida_em)}` : ''}`}
                </Texto>
              ) : null}
              {l.pode_decidir && l.aprovacao !== 'APROVADA' ? (
                <View className="flex-row gap-2">
                  <Botao titulo="Aprovar" icone="checkmark" tamanho="sm" style={{ flex: 1 }} carregando={decidir.isPending && decidir.variables?.id === l.id} onPress={() => aprovar(l)} />
                  {l.aprovacao !== 'RECUSADA' ? <Botao titulo="Recusar" icone="close" variante="secundario" tamanho="sm" style={{ flex: 1 }} onPress={() => setRecusando(l)} /> : null}
                </View>
              ) : null}
            </Cartao>
          ))
        ) : (
          <EstadoVazio icone="checkmark-done-circle-outline" titulo="Nada aqui" texto="Quando a equipe concluir um conteúdo, ele aparece para você conferir." />
        )
      ) : null}

      <Folha
        aberta={!!recusando}
        titulo="Recusar a entrega"
        aoFechar={() => {
          setRecusando(null);
          setMotivo('');
        }}>
        <Texto variante="legenda" tom="suave">
          {recusando ? `${recusando.pessoa?.nome ?? ''} · ${recusando.conteudo.titulo}` : ''}
        </Texto>
        <Campo rotulo="Motivo *" placeholder="É o que a pessoa lê para corrigir e reenviar" multiline value={motivo} onChangeText={setMotivo} />
        {decidir.isError ? (
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(decidir.error)}
          </Texto>
        ) : null}
        <Botao
          titulo="Confirmar recusa"
          variante="perigo"
          desativado={!motivo.trim()}
          carregando={decidir.isPending}
          onPress={() =>
            recusando &&
            decidir.mutate(
              { id: recusando.id, decisao: 'recusar', observacao: motivo.trim() },
              {
                onSuccess: () => {
                  setRecusando(null);
                  setMotivo('');
                },
              },
            )
          }
        />
      </Folha>
    </TelaModulo>
  );
}
