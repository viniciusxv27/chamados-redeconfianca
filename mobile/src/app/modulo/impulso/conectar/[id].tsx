import * as Haptics from 'expo-haptics';
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, Platform, View } from 'react-native';

import { TelaModulo, abrirArquivo } from '@/components/modulos/comum';
import { ItemDaEntrega, situacao } from '@/components/modulos/impulso/conectar';
import { ArquivosEscolhidos, Aviso, Folha } from '@/components/modulos/impulso/form';
import { Botao, BotaoIcone, Campo, Cartao, Chip, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useAcaoConteudo, useConteudo } from '@/hooks/modulos/impulso';
import { mensagemDoErro } from '@/services/api';
import { type ArquivoLocal, type DetalheConteudo, impulsoConectar } from '@/services/modulos/impulso';
import { abrirNoPortal } from '@/utils/links';

/**
 * Um conteúdo do Conectar (/impulso/conectar/<id>/): material, a minha entrega (vários itens, arquivo ou
 * link) e o "concluir". Vídeo hospedado precisa ser assistido até o fim — isso o portal acompanha, então
 * abre a página do conteúdo dentro do app.
 */
export default function ConteudoConectar() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const { data, isPending, error, refetch, isRefetching } = useConteudo(numero);
  return (
    <TelaModulo
      titulo={data?.titulo ?? 'Conteúdo'}
      subtitulo={data?.rotulo ?? 'Conectar'}
      esqueleto="detalhe"
      carregando={isPending}
      erro={data ? undefined : error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={data ? <BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => abrirNoPortal(data.url_web, data.titulo)} /> : undefined}>
      {data ? <Corpo c={data} /> : null}
    </TelaModulo>
  );
}

function Corpo({ c }: { c: DetalheConteudo }) {
  const entregar = useAcaoConteudo(c.id, (e: { url?: string; titulo?: string; arquivos?: ArquivoLocal[] }) => impulsoConectar.entregar(c.id, e));
  const remover = useAcaoConteudo(c.id, (entregaId: number) => impulsoConectar.removerItem(entregaId));
  const [aprendizado, setAprendizado] = useState(c.relato_curso?.aprendizado ?? '');
  const [aplicacao, setAplicacao] = useState(c.relato_curso?.aplicacao ?? '');
  const [nota, setNota] = useState<number | null>(c.relato_curso?.nota_curso ?? null);
  // Curso (04/12/2026): o que aprendeu, o que vai implementar e a nota vão junto com a conclusão.
  const concluir = useAcaoConteudo(c.id, () =>
    impulsoConectar.concluir(c.id, c.pede_relato_curso ? { aprendizado: aprendizado.trim(), aplicacao: aplicacao.trim(), nota_curso: nota } : undefined),
  );
  const minimo = c.minimo_relato_curso ?? 20;
  const faltaRelato = !!c.pede_relato_curso && (aprendizado.trim().length < minimo || aplicacao.trim().length < minimo || nota == null);
  const [modo, setModo] = useState<'arquivo' | 'link' | null>(null);
  const [arquivos, setArquivos] = useState<ArquivoLocal[]>([]);
  const [url, setUrl] = useState('');
  const [titulo, setTitulo] = useState('');
  const s = situacao(c.minha_conclusao);
  const precisaVideo = c.video_reproduzivel && !c.minha_conclusao?.video_concluido;

  function fechar() {
    setModo(null);
    setArquivos([]);
    setUrl('');
    setTitulo('');
  }

  return (
    <>
      <Cartao style={{ padding: 16, gap: 10 }}>
        <View className="flex-row flex-wrap gap-2">
          <Selo texto={s.texto} cor={s.cor} />
          {c.exige_entrega ? <Selo texto="Pede entrega" cor={marca[500]} ponto={false} /> : null}
          {!c.no_periodo ? <Selo texto="Fora do período" cor="#6B7280" ponto={false} /> : null}
        </View>
        {c.descricao ? <Texto selectable>{c.descricao}</Texto> : null}
        {c.minha_conclusao?.observacao ? (
          <Aviso cor={c.minha_conclusao.aprovacao === 'RECUSADA' ? estado.perigo : estado.sucesso} icone="chatbox-ellipses-outline">
            <Texto variante="legenda">{`Retorno de quem conferiu: ${c.minha_conclusao.observacao}`}</Texto>
          </Aviso>
        ) : null}
        <View className="flex-row flex-wrap gap-2">
          {c.documento ? <Botao titulo="Abrir o material" icone="document-text-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => c.documento && void abrirArquivo(c.documento, c.titulo)} /> : null}
          {c.link_externo ? <Botao titulo="Abrir o link" icone="link-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => c.link_externo && void abrirNoPortal(c.link_externo, c.titulo)} /> : null}
          {c.video ? <Botao titulo="Assistir o vídeo" icone="play-circle-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => abrirNoPortal(c.url_web, c.titulo)} /> : null}
        </View>
        {precisaVideo ? (
          <Texto variante="legenda" tom="fraco">
            O vídeo precisa ser assistido até o fim para concluir — o portal acompanha onde você parou.
          </Texto>
        ) : null}
      </Cartao>

      <Cartao style={{ padding: 16, gap: 10 }}>
        <Texto variante="rotulo" tom="suave">
          {`Minha entrega${c.meus_itens.length ? ` (${c.meus_itens.length})` : ''}`}
        </Texto>
        {c.meus_itens.length ? (
          c.meus_itens.map((i, n) => (
            <ItemDaEntrega
              key={`${i.id ?? 'x'}-${n}`}
              item={i}
              aoRemover={
                i.pode_remover && i.id
                  ? () =>
                      Alert.alert('Tirar este item?', i.nome, [
                        { text: 'Cancelar', style: 'cancel' },
                        { text: 'Tirar', style: 'destructive', onPress: () => remover.mutate(i.id as number, { onError: (e) => Alert.alert('Não foi possível', mensagemDoErro(e)) }) },
                      ])
                  : undefined
              }
            />
          ))
        ) : (
          <Texto variante="legenda" tom="fraco">
            {c.exige_entrega ? 'Este conteúdo pede entrega: anexe pelo menos um arquivo ou link antes de concluir.' : 'Nenhum item anexado. A entrega é opcional aqui.'}
          </Texto>
        )}
        {c.pode_mexer_na_entrega ? (
          <View className="flex-row flex-wrap gap-2">
            <Botao titulo="Foto ou arquivo" icone="attach" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setModo('arquivo')} />
            <Botao titulo="Link" icone="link" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setModo('link')} />
          </View>
        ) : (
          <Texto variante="legenda" tom="fraco">
            Entrega aprovada: os itens ficam como prova do ponto que já valeu.
          </Texto>
        )}
      </Cartao>

      {c.pode_concluir ? (
        <View className="gap-2">
          {c.pede_relato_curso ? (
            <Cartao style={{ padding: 16, gap: 10 }}>
              <Texto variante="corpoForte">Sobre o curso</Texto>
              <Campo
                rotulo="O que você aprendeu?"
                value={aprendizado}
                onChangeText={setAprendizado}
                multiline
                maxLength={4000}
                ajuda={`Pelo menos ${minimo} caracteres.`}
              />
              <Campo
                rotulo="O que vai implementar no dia a dia?"
                value={aplicacao}
                onChangeText={setAplicacao}
                multiline
                maxLength={4000}
                ajuda={`Pelo menos ${minimo} caracteres.`}
              />
              <Texto variante="legenda" tom="suave">
                Nota para o curso (0 a 10)
              </Texto>
              <View className="flex-row flex-wrap gap-2">
                {Array.from({ length: 11 }, (_x, n) => (
                  <Chip key={n} rotulo={String(n)} ativo={nota === n} onPress={() => setNota(n)} />
                ))}
              </View>
            </Cartao>
          ) : null}
          {concluir.isError ? (
            <Texto variante="legenda" tom="perigo">
              {mensagemDoErro(concluir.error)}
            </Texto>
          ) : null}
          <Botao
            titulo={c.minha_conclusao?.aprovacao === 'RECUSADA' ? 'Reenviar para conferência' : 'Marcar como concluído'}
            icone="checkmark-done"
            carregando={concluir.isPending}
            desativado={precisaVideo || faltaRelato}
            onPress={() =>
              concluir.mutate(undefined, {
                onSuccess: (r) => {
                  if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
                  Alert.alert('Concluído', r.mensagem);
                },
              })
            }
          />
        </View>
      ) : null}

      <Folha aberta={modo != null} titulo={modo === 'link' ? 'Entregar um link' : 'Entregar arquivos'} aoFechar={fechar}>
        {modo === 'link' ? (
          <Campo rotulo="Endereço" placeholder="https://…" autoCapitalize="none" keyboardType="url" value={url} onChangeText={setUrl} />
        ) : (
          <ArquivosEscolhidos rotulo="Arquivos (foto, PDF, vídeo…)" arquivos={arquivos} aoMudar={setArquivos} maximo={20} limiteMb={100} ajuda="Até 20 por vez, 100 MB cada." />
        )}
        <Campo rotulo="Descrição (opcional)" value={titulo} onChangeText={setTitulo} maxLength={200} />
        {entregar.isError ? (
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(entregar.error)}
          </Texto>
        ) : null}
        <Botao
          titulo="Anexar à entrega"
          icone="cloud-upload-outline"
          carregando={entregar.isPending}
          desativado={modo === 'link' ? !url.trim() : !arquivos.length}
          onPress={() =>
            entregar.mutate(modo === 'link' ? { url: url.trim(), titulo: titulo.trim() } : { arquivos, titulo: titulo.trim() }, {
              onSuccess: () => {
                if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
                fechar();
              },
            })
          }
        />
      </Folha>
    </>
  );
}
