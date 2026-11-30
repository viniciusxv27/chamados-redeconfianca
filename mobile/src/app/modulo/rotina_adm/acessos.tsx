import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { avisarErro, avisarOk, Escolhas, Folha, IconeRedondo, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Botao, Campo, Cartao, EstadoVazio, Segmentado, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useAcessosRotina, useEditarAcessos } from '@/hooks/modulos/rotina_adm';
import type { Acessos } from '@/services/modulos/rotina_adm';

type Acesso = Acessos['acessos'][number];

/** Acessos da Rotina ADM (só SUPERADMIN): pessoas e grupos como Visualizador ou Gestor, e o link do grupo dos ADMs. */
export default function AcessosRotina() {
  const { data: d, isPending, isError, error, refetch, isRefetching } = useAcessosRotina();
  const editar = useEditarAcessos();
  const [tipo, setTipo] = useState<'u' | 'g'>('u');
  const [alvo, setAlvo] = useState<number | null>(null);
  const [papel, setPapel] = useState('VISUALIZADOR');
  const [link, setLink] = useState<string | null>(null);
  const [escolhido, setEscolhido] = useState<Acesso | null>(null);

  function enviar(campos: Parameters<typeof editar.mutate>[0], depois?: () => void) {
    editar.mutate(campos, {
      onSuccess: (r) => {
        depois?.();
        avisarOk(r.mensagem);
      },
      onError: (e) => avisarErro(e),
    });
  }

  return (
    <TelaModulo
      titulo="Acessos"
      subtitulo="Quem vê a Rotina ADM"
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {d ? (
        <>
          <Cartao style={{ padding: 16, gap: 12 }}>
            <Texto variante="corpoForte">Liberar</Texto>
            <Segmentado
              opcoes={[
                { valor: 'u', rotulo: 'Pessoa' },
                { valor: 'g', rotulo: 'Grupo' },
              ]}
              valor={tipo}
              aoMudar={(v) => {
                setTipo(v);
                setAlvo(null);
              }}
            />
            <Seletor
              rotulo={tipo === 'u' ? 'Pessoa' : 'Grupo de comunicação'}
              placeholder={tipo === 'u' ? 'Escolha a pessoa' : 'Escolha o grupo'}
              itens={tipo === 'u' ? d.usuarios : d.grupos}
              valor={alvo}
              aoEscolher={setAlvo}
            />
            <Escolhas opcoes={d.papeis} valor={papel} aoMudar={setPapel} />
            <Texto variante="legenda" tom="fraco">
              Visualizador vê a central e a missão da própria loja; Gestor escolhe a loja, monta o check-list e lança o Estoque Total.
            </Texto>
            <Botao
              titulo="Liberar"
              icone="add"
              desativado={!alvo}
              carregando={editar.isPending && editar.variables?.acao === 'adicionar'}
              onPress={() => alvo && enviar({ acao: 'adicionar', alvo: `${tipo}:${alvo}`, papel }, () => setAlvo(null))}
            />
          </Cartao>

          <View className="gap-3">
            <TituloSecao titulo={`Liberados (${d.acessos.length})`} />
            {d.acessos.length ? (
              d.acessos.map((a) => (
                <Cartao key={a.id} onPress={() => setEscolhido(a)} acessibilidade={`${a.nome}, ${a.papel_nome}`} style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
                  <IconeRedondo icone={a.tipo === 'grupo' ? 'people-outline' : 'person-outline'} cor={a.papel === 'GESTOR' ? estado.info : '#6B7280'} />
                  <View className="flex-1 gap-0.5">
                    <Texto variante="corpoForte" numberOfLines={1}>
                      {a.nome}
                    </Texto>
                    {a.detalhe ? (
                      <Texto variante="legenda" tom="suave" numberOfLines={1}>
                        {a.detalhe}
                      </Texto>
                    ) : null}
                  </View>
                  <Selo texto={a.papel_nome} cor={a.papel === 'GESTOR' ? estado.info : '#6B7280'} />
                </Cartao>
              ))
            ) : (
              <EstadoVazio icone="key-outline" titulo="Ninguém liberado" texto="Só o SUPERADMIN entra enquanto ninguém for liberado." />
            )}
          </View>

          <Cartao style={{ padding: 16, gap: 12 }}>
            <Texto variante="corpoForte">Grupo dos ADMs no WhatsApp</Texto>
            <Campo
              value={link ?? d.link_grupo_adm}
              onChangeText={setLink}
              placeholder="https://chat.whatsapp.com/…"
              autoCapitalize="none"
              autoCorrect={false}
              keyboardType="url"
              icone="logo-whatsapp"
            />
            <Botao
              titulo="Salvar link"
              variante="secundario"
              icone="save-outline"
              carregando={editar.isPending && editar.variables?.acao === 'link_grupo'}
              onPress={() => enviar({ acao: 'link_grupo', link_grupo_whatsapp: (link ?? d.link_grupo_adm).trim() }, () => setLink(null))}
            />
          </Cartao>
        </>
      ) : null}

      <Folha aberta={!!escolhido} titulo={escolhido?.nome ?? ''} aoFechar={() => setEscolhido(null)}>
        {escolhido && d ? (
          <>
            <Texto variante="legenda" tom="suave">
              Papel
            </Texto>
            <Escolhas
              opcoes={d.papeis}
              valor={escolhido.papel}
              aoMudar={(v) => enviar({ acao: 'papel', acesso: escolhido.id, papel: v }, () => setEscolhido(null))}
            />
            <Botao
              titulo="Remover acesso"
              icone="trash-outline"
              variante="perigo"
              onPress={() =>
                Alert.alert('Remover acesso?', `${escolhido.nome} deixa de ver a Rotina ADM.`, [
                  { text: 'Cancelar', style: 'cancel' },
                  { text: 'Remover', style: 'destructive', onPress: () => enviar({ acao: 'remover', acesso: escolhido.id }, () => setEscolhido(null)) },
                ])
              }
            />
          </>
        ) : null}
      </Folha>
    </TelaModulo>
  );
}
