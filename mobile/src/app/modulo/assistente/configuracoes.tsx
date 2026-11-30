/**
 * A chave do Claude (na web fica em /users/settings/): conectar a própria chave da Anthropic (o portal
 * testa antes de gravar), trocar o modelo, testar e desconectar. O SUPERADMIN também configura a chave
 * da empresa, que vale para todos no lugar da pessoal. A chave nunca volta do portal — só o final dela.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Botao, Campo, Cartao, Chip, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useChaveClaude, useEstadoAssistente } from '@/hooks/modulos/assistente';
import { mensagemDoErro } from '@/services/api';
import type { Conexao } from '@/services/modulos/assistente';
import { dataHora } from '@/utils/formatar';

function Modelos({ conexao, valor, aoMudar }: { conexao: Conexao; valor: string; aoMudar: (v: string) => void }) {
  return (
    <View className="gap-1.5">
      <Texto variante="legenda" tom="suave">
        Modelo
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        {conexao.modelos.map((m) => (
          <Chip key={m.valor} rotulo={m.rotulo.split(' — ')[0]} ativo={valor === m.valor} onPress={() => aoMudar(m.valor)} />
        ))}
      </View>
      <Texto variante="legenda" tom="fraco">
        {conexao.modelos.find((m) => m.valor === valor)?.rotulo ?? ''}
      </Texto>
    </View>
  );
}

function BlocoChave({
  titulo,
  texto,
  conectada,
  hint,
  modeloAtual,
  ultimoOk,
  conexao,
  ocupado,
  aoSalvar,
  aoTestar,
  aoRemover,
}: {
  titulo: string;
  texto: string;
  conectada: boolean;
  hint: string | null;
  modeloAtual: string | null;
  ultimoOk: string | null;
  conexao: Conexao;
  ocupado: boolean;
  aoSalvar: (chave: string, modelo: string) => void;
  aoTestar: () => void;
  aoRemover: () => void;
}) {
  const [chave, setChave] = useState('');
  const [modelo, setModelo] = useState(modeloAtual ?? conexao.modelos[0]?.valor ?? '');
  return (
    <Cartao style={{ padding: 16, gap: 12 }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="titulo3" className="flex-1">
          {titulo}
        </Texto>
        <Selo texto={conectada ? `Conectada ${hint ?? ''}`.trim() : 'Sem chave'} cor={conectada ? estado.sucesso : '#6B7280'} />
      </View>
      <Texto variante="legenda" tom="suave">
        {texto}
      </Texto>
      {conectada && ultimoOk ? (
        <Texto variante="legenda" tom="fraco">
          Último teste OK: {dataHora(ultimoOk)}
        </Texto>
      ) : null}
      <Campo rotulo={conectada ? 'Trocar a chave (opcional)' : 'Chave da Anthropic'} placeholder="sk-ant-…" value={chave} onChangeText={setChave} senha autoCapitalize="none" autoCorrect={false} />
      <Modelos conexao={conexao} valor={modelo} aoMudar={setModelo} />
      <Botao
        titulo={chave.trim() ? 'Testar e salvar' : conectada ? 'Salvar o modelo' : 'Conectar'}
        icone="key-outline"
        carregando={ocupado}
        desativado={!conectada && !chave.trim()}
        onPress={() => (aoSalvar(chave.trim(), modelo), setChave(''))}
      />
      {conectada ? (
        <View className="flex-row gap-2">
          <Botao titulo="Testar" variante="secundario" icone="pulse-outline" larguraTotal={false} style={{ flex: 1 }} desativado={ocupado} onPress={aoTestar} />
          <Botao titulo="Remover" variante="secundario" icone="trash-outline" larguraTotal={false} style={{ flex: 1 }} desativado={ocupado} onPress={aoRemover} />
        </View>
      ) : null}
    </Cartao>
  );
}

export default function ConfiguracoesAssistente() {
  const { data, isPending, error, refetch, isRefetching } = useEstadoAssistente();
  const acao = useChaveClaude();
  const c = data?.conexao;

  function rodar(a: Parameters<typeof acao.mutate>[0]) {
    acao.mutate(a, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  }

  function confirmar(titulo: string, texto: string, a: Parameters<typeof acao.mutate>[0]) {
    Alert.alert(titulo, texto, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Remover', style: 'destructive', onPress: () => rodar(a) },
    ]);
  }

  return (
    <TelaModulo titulo="Chave do Claude" subtitulo="Assistente" carregando={isPending} erro={data ? undefined : error} aoAtualizar={refetch} atualizando={isRefetching}>
      {c ? (
        <>
          {c.chave_empresa ? (
            <Cartao style={{ padding: 14 }}>
              <Texto variante="corpo">A chave da empresa está configurada: todo mundo usa ela no Assistente, no lugar da pessoal.</Texto>
            </Cartao>
          ) : null}
          <BlocoChave
            key={`p-${c.key_hint}-${c.modelo}`}
            titulo="Sua chave"
            texto="Cole a sua chave da Anthropic (começa com “sk-ant-”). O portal testa antes de gravar e guarda cifrada."
            conectada={c.conectado}
            hint={c.key_hint}
            modeloAtual={c.modelo}
            ultimoOk={c.ultimo_ok_em}
            conexao={c}
            ocupado={acao.isPending}
            aoSalvar={(api_key, modelo) => rodar({ tipo: 'conectar', api_key, modelo })}
            aoTestar={() => rodar({ tipo: 'testar' })}
            aoRemover={() => confirmar('Desconectar o Claude?', 'A sua chave é removida.', { tipo: 'desconectar' })}
          />
          {c.e_superadmin && c.empresa ? (
            <BlocoChave
              key={`e-${c.empresa.key_hint}-${c.empresa.modelo}`}
              titulo="Chave da empresa"
              texto={`Vale para todos no lugar da pessoal (as ferramentas continuam com as permissões de quem pergunta).${c.empresa.definida_por ? ` Definida por ${c.empresa.definida_por}.` : ''}`}
              conectada={c.empresa.configurada}
              hint={c.empresa.key_hint}
              modeloAtual={c.empresa.modelo}
              ultimoOk={c.empresa.ultimo_ok_em}
              conexao={c}
              ocupado={acao.isPending}
              aoSalvar={(api_key, modelo) => rodar({ tipo: 'empresa_salvar', api_key, modelo })}
              aoTestar={() => rodar({ tipo: 'empresa_testar' })}
              aoRemover={() => confirmar('Remover a chave da empresa?', 'Cada um volta a usar a própria chave.', { tipo: 'empresa_remover' })}
            />
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
