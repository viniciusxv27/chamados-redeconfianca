/**
 * Quem acessa a Gestão de metas (/gestao-metas/acessos/, só SUPERADMIN): liberar pessoa ou grupo como
 * Editor ou Visualizador, trocar o papel e remover — pela view do portal.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Botao, BotaoIcone, Cartao, Entrada, EstadoVazio, Icone, Segmentado, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import { useAcessosMetas, useMudarAcessoMetas } from '@/hooks/modulos/gestao_metas';
import { mensagemDoErro } from '@/services/api';
import type { PapelAcesso } from '@/services/modulos/gestao_metas';

export default function AcessosMetas() {
  const { data, isPending, error, refetch, isRefetching } = useAcessosMetas();
  const mudar = useMudarAcessoMetas();
  const [tipo, setTipo] = useState<'u' | 'g'>('u');
  const [alvo, setAlvo] = useState<number | null>(null);
  const [papel, setPapel] = useState<PapelAcesso>('VISUALIZADOR');

  function feito(r: { mensagem: string }) {
    Alert.alert('Pronto', r.mensagem);
  }
  function falhou(e: unknown) {
    Alert.alert('Não deu certo', mensagemDoErro(e));
  }

  function liberar() {
    if (!alvo) return;
    mudar.mutate({ acao: 'adicionar', alvo: `${tipo}:${alvo}`, papel }, { onSuccess: (r) => (setAlvo(null), feito(r)), onError: falhou });
  }

  function remover(id: number, nome: string) {
    Alert.alert('Tirar o acesso?', nome, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Remover', style: 'destructive', onPress: () => mudar.mutate({ acao: 'remover', acesso: id }, { onSuccess: feito, onError: falhou }) },
    ]);
  }

  return (
    <TelaModulo titulo="Acessos" subtitulo="O SUPERADMIN sempre entra; para os demais o módulo não existe" carregando={isPending} erro={data ? undefined : error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data ? (
        <>
          <Cartao style={{ padding: 16, gap: 12 }}>
            <Texto variante="titulo3">Liberar</Texto>
            <Texto variante="legenda" tom="suave">
              Editor: abre competência, digita metas, importa e fecha o mês. Visualizador: só vê e exporta.
            </Texto>
            <Segmentado
              opcoes={[
                { valor: 'u', rotulo: 'Pessoa' },
                { valor: 'g', rotulo: 'Grupo' },
              ]}
              valor={tipo}
              aoMudar={(v) => (setTipo(v), setAlvo(null))}
            />
            <Seletor
              rotulo={tipo === 'u' ? 'Pessoa' : 'Grupo'}
              placeholder={tipo === 'u' ? 'Escolha a pessoa…' : 'Escolha o grupo…'}
              itens={tipo === 'u' ? data.pessoas.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.detalhe ?? undefined })) : data.grupos}
              valor={alvo}
              aoEscolher={setAlvo}
            />
            <Segmentado opcoes={data.papeis} valor={papel} aoMudar={setPapel} />
            <Botao titulo="Liberar" icone="checkmark" onPress={liberar} desativado={!alvo} carregando={mudar.isPending} />
          </Cartao>

          <Texto variante="titulo3">Liberados ({data.acessos.length})</Texto>
          {data.acessos.length ? (
            data.acessos.map((a, i) => (
              <Entrada key={a.id} indice={i < 8 ? i : 0}>
                <Cartao style={{ padding: 14, gap: 10 }}>
                  <View className="flex-row items-center gap-2.5">
                    <Icone nome={a.tipo === 'grupo' ? 'people-outline' : 'person-outline'} tamanho={18} cor={a.tipo === 'grupo' ? estado.info : marca[500]} />
                    <View className="flex-1">
                      <Texto variante="corpoForte">{a.nome}</Texto>
                      <Texto variante="legenda" tom="fraco">
                        {[a.tipo === 'grupo' ? 'grupo' : null, a.detalhe].filter(Boolean).join(' · ') || ' '}
                      </Texto>
                    </View>
                    <BotaoIcone icone="trash-outline" rotulo="Remover" cor={estado.perigo} onPress={() => remover(a.id, a.nome)} />
                  </View>
                  <Segmentado opcoes={data.papeis} valor={a.papel} aoMudar={(v) => v !== a.papel && mudar.mutate({ acao: 'papel', acesso: a.id, papel: v }, { onError: falhou })} />
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="lock-closed-outline" titulo="Ninguém liberado" texto="Por enquanto só o SUPERADMIN entra." />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
