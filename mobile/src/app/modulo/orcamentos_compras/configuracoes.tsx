import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Aviso, Secao, SeletorOpcao } from '@/components/modulos/cartoes/pecas';
import { mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { EscolhaEmChips } from '@/components/modulos/ponto/campos';
import { Botao, Campo, Cartao, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAtualizarGrupos, useConfiguracoesCompras, useGravarCompras } from '@/hooks/modulos/orcamentos_compras';
import { orcamentosCompras } from '@/services/modulos/orcamentos_compras';

/** Grupo do WhatsApp e pessoas do módulo (/orcamentos-compras/configuracoes/): só o SUPERADMIN. */
export default function ConfiguracoesCompras() {
  const { data, isPending, error, refetch, isRefetching } = useConfiguracoesCompras();
  const gravar = useGravarCompras(orcamentosCompras.configurar);
  const atualizar = useAtualizarGrupos();
  const [grupo, setGrupo] = useState('');
  const [jid, setJid] = useState('');
  const [nome, setNome] = useState('');
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [papel, setPapel] = useState('GESTOR');

  const salvar = (corpo: Parameters<typeof orcamentosCompras.configurar>[0], depois?: () => void) =>
    gravar.mutate(corpo, {
      onSuccess: (r) => {
        depois?.();
        Alert.alert('Pronto', r.mensagem);
      },
      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
    });
  const limparGrupo = () => (setGrupo(''), setJid(''), setNome(''));

  return (
    <TelaModulo titulo="Grupo e pessoas" subtitulo="Orçamentos de Compras" carregando={isPending} erro={data ? undefined : error} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <Secao titulo="Grupo de compras no WhatsApp">
            <Cartao style={{ padding: 16, gap: 14 }}>
              <Texto variante="legenda" tom="suave">
                Cada orçamento lançado vai para este grupo, pelo número do portal, que precisa estar nele.
              </Texto>
              <Texto variante="corpoForte">{data.grupo.jid ? `Hoje: ${data.grupo.nome}` : 'Nenhum grupo escolhido'}</Texto>
              {data.erro_grupos ? <Aviso texto={`Não deu para listar os grupos: ${data.erro_grupos} Digite o remoteJid abaixo.`} /> : null}
              <SeletorOpcao rotulo="Escolher da lista" placeholder="Escolha o grupo" opcoes={data.grupos.map((g) => ({ valor: g.id, rotulo: g.membros ? `${g.nome} (${g.membros})` : g.nome }))} valor={grupo} aoEscolher={setGrupo} />
              <Botao titulo="Atualizar a lista" icone="refresh" variante="fantasma" tamanho="sm" carregando={atualizar.isPending} onPress={() => atualizar.mutate(undefined, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })} />
              <Campo rotulo="Ou o remoteJid do grupo" placeholder="120363000000000000@g.us" autoCapitalize="none" autoCorrect={false} value={jid} onChangeText={setJid} />
              <Campo rotulo="Nome para mostrar (opcional)" value={nome} onChangeText={setNome} maxLength={200} />
              <Botao titulo="Salvar grupo" icone="save-outline" desativado={!grupo && !jid.trim()} carregando={gravar.isPending} onPress={() => salvar({ acao: 'grupo', grupo_lista: grupo, grupo_digitado: jid.trim(), grupo_nome: nome.trim() }, limparGrupo)} />
              {data.grupo.jid ? (
                <Botao
                  titulo="Parar de mandar para o WhatsApp"
                  variante="fantasma"
                  tamanho="sm"
                  onPress={() =>
                    Alert.alert('Tirar o grupo?', 'Os orçamentos deixam de ir para o WhatsApp.', [
                      { text: 'Cancelar', style: 'cancel' },
                      { text: 'Tirar', style: 'destructive', onPress: () => salvar({ acao: 'grupo' }, limparGrupo) },
                    ])
                  }
                />
              ) : null}
            </Cartao>
          </Secao>

          <Secao titulo="Quem usa o módulo">
            <Cartao style={{ padding: 16, gap: 14 }}>
              <Texto variante="legenda" tom="suave">
                Gestor lança os orçamentos, reenvia e comenta. Diretoria vota, dá a resposta definitiva e comenta. O SUPERADMIN faz tudo.
              </Texto>
              <Seletor rotulo="Pessoa" placeholder="Escolha" itens={data.candidatos.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.setor ?? undefined }))} valor={pessoa} aoEscolher={setPessoa} />
              <EscolhaEmChips rotulo="Papel" opcoes={data.papeis} valor={papel} aoEscolher={setPapel} />
              <Botao titulo="Adicionar" icone="person-add-outline" desativado={!pessoa} carregando={gravar.isPending} onPress={() => pessoa && salvar({ acao: 'acesso', user: pessoa, papel }, () => setPessoa(null))} />
            </Cartao>
            {data.acessos.map((a) => (
              <Cartao key={a.id} style={{ padding: 14 }}>
                <View className="flex-row items-center gap-3">
                  <View className="flex-1">
                    <Texto variante="corpoForte">{a.pessoa.nome}</Texto>
                    <Texto variante="legenda" tom="suave">
                      {`${a.papel_nome}${a.pessoa.setor ? ` · ${a.pessoa.setor}` : ''}`}
                    </Texto>
                  </View>
                  <Botao
                    titulo="Tirar"
                    variante="fantasma"
                    tamanho="sm"
                    larguraTotal={false}
                    onPress={() =>
                      Alert.alert('Tirar o acesso?', `${a.pessoa.nome} deixa de usar os Orçamentos de Compras.`, [
                        { text: 'Cancelar', style: 'cancel' },
                        { text: 'Tirar', style: 'destructive', onPress: () => salvar({ acao: 'remover', acesso: a.id }) },
                      ])
                    }
                  />
                </View>
              </Cartao>
            ))}
          </Secao>
        </>
      ) : null}
    </TelaModulo>
  );
}
