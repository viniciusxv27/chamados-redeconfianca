import * as Haptics from 'expo-haptics';
import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert, Platform, ScrollView, View } from 'react-native';

import { TelaModulo, abrirArquivo } from '@/components/modulos/comum';
import { CampoData, Folha, isoDaData } from '@/components/modulos/impulso/form';
import { Botao, BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import { useDecidirIdeia, useInovar } from '@/hooks/modulos/impulso';
import { mensagemDoErro } from '@/services/api';
import type { IdeiaImpulso, Inovar } from '@/services/modulos/impulso';
import { tempoRelativo } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const COR_STATUS: Record<IdeiaImpulso['status'], string> = { NOVA: estado.info, EM_ANALISE: estado.alerta, APROVADA: estado.sucesso, ARQUIVADA: '#6B7280' };

/**
 * Inovar (/impulso/inovar/): cada um vê as suas ideias (e as em que entrou); o gestor vê todas sem o
 * autor e decide — aprovar pede executor e prazo e abre a atividade no Kanban dele.
 */
export default function InovarImpulso() {
  const [status, setStatus] = useState('');
  const [tipo, setTipo] = useState('');
  const { data, isPending, error, refetch, isRefetching } = useInovar({ status, tipo });
  const [decidindo, setDecidindo] = useState<IdeiaImpulso | null>(null);

  return (
    <TelaModulo
      titulo="Inovar"
      subtitulo={data?.is_gestor ? 'Ideias da equipe (sem o autor)' : 'Minhas ideias'}
      carregando={isPending}
      erro={data ? undefined : error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir o Inovar no portal" onPress={() => abrirNoPortal('/impulso/inovar/')} />}>
      <Botao titulo="Nova ideia" icone="bulb-outline" onPress={() => router.push('/modulo/impulso/inovar/nova' as Href)} />
      {data ? (
        <>
          {data.is_gestor ? (
            <Cartao style={{ padding: 14, gap: 8 }}>
              <Texto variante="legenda" tom="suave">
                {`${data.nao_decididas ?? 0} ideia(s) nova(s) sem decisão. A avaliação é da ideia, não de quem escreveu.`}
              </Texto>
              <View className="flex-row flex-wrap gap-2">
                <Botao titulo="Decidir em lote" icone="albums-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => abrirNoPortal('/impulso/inovar/', 'Inovar')} />
                {data.pode_adm ? <Botao titulo="Quem vê a autoria" icone="eye-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => abrirNoPortal('/impulso/inovar/adm/', 'Autoria das ideias')} /> : null}
              </View>
            </Cartao>
          ) : data.pode_adm ? (
            <Botao titulo="Quem vê a autoria" icone="eye-outline" variante="secundario" tamanho="sm" onPress={() => abrirNoPortal('/impulso/inovar/adm/', 'Autoria das ideias')} />
          ) : null}
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            <Chip rotulo="Todas" ativo={!status} onPress={() => setStatus('')} />
            {data.status.map((s) => (
              <Chip key={s.valor} rotulo={s.rotulo} ativo={status === s.valor} onPress={() => setStatus(s.valor)} />
            ))}
          </ScrollView>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            <Chip rotulo="Os dois tipos" ativo={!tipo} onPress={() => setTipo('')} />
            {data.tipos.map((s) => (
              <Chip key={s.valor} rotulo={s.rotulo} ativo={tipo === s.valor} onPress={() => setTipo(s.valor)} />
            ))}
          </ScrollView>
          {data.ideias.length ? (
            data.ideias.map((i) => <CartaoIdeia key={i.id} ideia={i} gestor={data.is_gestor} aoDecidir={() => setDecidindo(i)} />)
          ) : (
            <EstadoVazio icone="bulb-outline" titulo="Nenhuma ideia aqui" texto="Toque em Nova ideia para mandar a sua." />
          )}
          {data.total > data.ideias.length ? (
            <Texto variante="legenda" tom="fraco" className="text-center">
              {`Mostrando ${data.ideias.length} de ${data.total}. Use os filtros ou abra no portal para ver todas.`}
            </Texto>
          ) : null}
        </>
      ) : null}
      {decidindo && data ? <FolhaDecisao ideia={decidindo} dados={data} aoFechar={() => setDecidindo(null)} /> : null}
    </TelaModulo>
  );
}

function CartaoIdeia({ ideia, gestor, aoDecidir }: { ideia: IdeiaImpulso; gestor: boolean; aoDecidir: () => void }) {
  return (
    <Cartao style={{ padding: 16, gap: 8 }}>
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={ideia.status_nome} cor={COR_STATUS[ideia.status]} />
        <Selo texto={ideia.tipo_nome} cor={ideia.tipo === 'PROJETO' ? '#8B5CF6' : marca[500]} ponto={false} />
        {ideia.sou_participante ? <Selo texto="Você participa" cor={estado.info} ponto={false} /> : null}
      </View>
      <Texto variante="corpoForte" selectable>
        {ideia.descricao}
      </Texto>
      <Texto variante="legenda" tom="suave">
        {`Impacto: ${ideia.setor_impacto} · ${tempoRelativo(ideia.criado_em)}${ideia.autor ? ` · ${ideia.minha ? 'sua' : ideia.autor.nome}` : ''}`}
      </Texto>
      <Texto variante="legenda" tom="fraco" selectable>
        {`Motivo: ${ideia.motivo}`}
      </Texto>
      {ideia.como_funciona_hoje ? (
        <Texto variante="legenda" tom="fraco" selectable>
          {`Hoje: ${ideia.como_funciona_hoje}`}
        </Texto>
      ) : null}
      {ideia.como_deveria_ser ? (
        <Texto variante="legenda" tom="fraco" selectable>
          {`Deveria ser: ${ideia.como_deveria_ser}`}
        </Texto>
      ) : null}
      {ideia.equipe.length ? (
        <Texto variante="legenda" tom="fraco">
          {`Junto com: ${ideia.equipe.map((p) => p.nome).join(', ')}`}
        </Texto>
      ) : null}
      {ideia.resposta_gestor ? (
        <Texto variante="legenda" tom="suave">
          {`Retorno do gestor: ${ideia.resposta_gestor}`}
        </Texto>
      ) : null}
      {ideia.executor ? (
        <Texto variante="legenda" tom="sucesso">
          {`Executor: ${ideia.executor.nome}${ideia.prazo ? ` · prazo ${ideia.prazo.split('-').reverse().join('/')}` : ''}`}
        </Texto>
      ) : null}
      {ideia.anexos.length ? (
        <View className="flex-row flex-wrap gap-2">
          {ideia.anexos.map((a) => (
            <Botao key={a.id} titulo={a.nome} icone="document-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => a.url && void abrirArquivo(a.url, a.nome)} />
          ))}
        </View>
      ) : null}
      <View className="flex-row flex-wrap gap-2">
        {ideia.meta_gerada ? <Botao titulo="Ver a atividade" icone="arrow-forward" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => router.push(`/modulo/impulso/${ideia.meta_gerada}` as Href)} /> : null}
        {ideia.pode_editar ? <Botao titulo="Editar" icone="create-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => abrirNoPortal(ideia.url_editar, 'Editar ideia')} /> : null}
        {gestor ? <Botao titulo="Decidir" icone="git-branch-outline" tamanho="sm" larguraTotal={false} onPress={aoDecidir} /> : null}
      </View>
    </Cartao>
  );
}

function FolhaDecisao({ ideia, dados, aoFechar }: { ideia: IdeiaImpulso; dados: Inovar; aoFechar: () => void }) {
  const decidir = useDecidirIdeia();
  const [status, setStatus] = useState<string>(ideia.status === 'NOVA' ? 'APROVADA' : ideia.status);
  const [resposta, setResposta] = useState(ideia.resposta_gestor ?? '');
  const [executor, setExecutor] = useState<number | null>(ideia.executor?.id ?? null);
  const [prazo, setPrazo] = useState(ideia.prazo ? ideia.prazo.split('-').reverse().join('/') : '');
  const aprovando = status === 'APROVADA';
  const pronto = !aprovando || (!!executor && !!isoDaData(prazo));
  return (
    <Folha aberta titulo="Decidir a ideia" aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave" numberOfLines={3}>
        {ideia.descricao}
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        {dados.status.map((s) => (
          <Chip key={s.valor} rotulo={s.rotulo} ativo={status === s.valor} onPress={() => setStatus(s.valor)} />
        ))}
      </View>
      {aprovando ? (
        <>
          <Seletor rotulo="Quem vai executar *" placeholder="Escolha" itens={dados.executores ?? []} valor={executor} aoEscolher={setExecutor} />
          <CampoData rotulo="Até quando *" valor={prazo} aoMudar={setPrazo} />
          <Texto variante="legenda" tom="fraco">
            Aprovada, a ideia vira atividade no Kanban de quem executa (o ponto focal), sem o nome de quem teve a ideia.
          </Texto>
        </>
      ) : null}
      <Campo rotulo="Retorno ao autor (opcional)" multiline value={resposta} onChangeText={setResposta} />
      {decidir.isError ? (
        <Texto variante="legenda" tom="perigo">
          {mensagemDoErro(decidir.error)}
        </Texto>
      ) : null}
      <Botao
        titulo="Salvar decisão"
        icone="checkmark"
        desativado={!pronto}
        carregando={decidir.isPending}
        onPress={() =>
          decidir.mutate(
            { id: ideia.id, status, resposta_gestor: resposta.trim(), executor: aprovando ? executor : null, prazo: aprovando ? isoDaData(prazo) : '' },
            {
              onSuccess: (r) => {
                if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
                aoFechar();
                Alert.alert('Ideia atualizada', r.mensagem);
              },
            },
          )
        }
      />
    </Folha>
  );
}
