/** Grupos de comunicação (CommunicationGroup) — /users/manage/groups/: lista e criar. */
import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { EscolherPessoas } from '@/components/chamados/escolher-pessoas';
import { AvisoErro, Folha } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import { BotaoIcone, Campo, Cartao, Icone, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useCriarGrupo, useGruposComunicacao } from '@/hooks/modulos/usuarios';
import { mensagemDoErro } from '@/services/api';
import type { Pessoa } from '@/services/tipos';

export default function Grupos() {
  const { data, isPending, error, refetch, isRefetching } = useGruposComunicacao();
  const [novo, setNovo] = useState(false);
  return (
    <TelaModulo
      titulo="Grupos"
      subtitulo={data ? `${data.pessoas_em_grupos} pessoas em algum grupo` : 'Comunicação'}
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="add" rotulo="Novo grupo" onPress={() => setNovo(true)} />}>
      {(data?.resultados ?? []).map((g) => (
        <Cartao key={g.id} onPress={() => router.push({ pathname: '/modulo/usuarios/grupo/[id]', params: { id: String(g.id) } } as unknown as Href)} style={{ padding: 16, flexDirection: 'row', alignItems: 'center', gap: 12, opacity: g.ativo ? 1 : 0.6 }}>
          <Icone nome="people-circle-outline" tamanho={28} cor={marca[500]} />
          <View className="flex-1">
            <Texto variante="corpoForte">{g.nome}</Texto>
            <Texto variante="legenda" tom="fraco" numberOfLines={1}>
              {`${g.membros} ${g.membros === 1 ? 'membro' : 'membros'}${g.descricao ? ` · ${g.descricao}` : ''}${g.ativo ? '' : ' · inativo'}`}
            </Texto>
          </View>
        </Cartao>
      ))}
      <FolhaNovoGrupo key={String(novo)} aberta={novo} aoFechar={() => setNovo(false)} />
    </TelaModulo>
  );
}

function FolhaNovoGrupo({ aberta, aoFechar }: { aberta: boolean; aoFechar: () => void }) {
  const criar = useCriarGrupo();
  const [nome, setNome] = useState('');
  const [descricao, setDescricao] = useState('');
  const [pessoas, setPessoas] = useState<Pessoa[]>([]);
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Novo grupo"
      acao={{
        titulo: 'Criar grupo',
        carregando: criar.isPending,
        desativado: !nome.trim(),
        onPress: () => criar.mutate({ nome: nome.trim(), descricao: descricao.trim(), pessoas: pessoas.map((p) => p.id) }, { onSuccess: aoFechar }),
      }}>
      <Campo rotulo="Nome" value={nome} onChangeText={setNome} />
      <Campo rotulo="Descrição" value={descricao} onChangeText={setDescricao} />
      <EscolherPessoas rotulo="Membros" escolhidas={pessoas} aoMudar={setPessoas} />
      <AvisoErro mensagem={criar.isError ? mensagemDoErro(criar.error) : null} />
    </Folha>
  );
}
