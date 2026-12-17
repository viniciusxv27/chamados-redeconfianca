/**
 * Novo contato ou editar (?id=) — o formulário da tela /contatos/ da web (SUPERADMIN e gestores).
 * Grava pela view ``salvar`` da web (mesmas conferências: nome, setor, WhatsApp com DDD, e-mail). A ligação com o
 * cadastro do portal traz só a foto e o nome: telefone e e-mail aqui são os que o contato publica.
 */
import { router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, Switch, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { AZUL_CONTATOS } from '@/components/modulos/contatos/pecas';
import { Avatar, Botao, Campo, Cartao, Chip, Pressionavel, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useContatos, useExcluirContato, usePessoasCadastro, useSalvarContato } from '@/hooks/modulos/contatos';
import { mensagemDoErro } from '@/services/api';
import type { CamposContato, Contato, ListaContatos } from '@/services/modulos/contatos';

const VAZIO: CamposContato = { pk: null, nome: '', cargo: '', setor: null, regiao: '', responsabilidades: '', telefone: '', email: '', user: null, supervisor: false, lidera: [] };

function campos(atual: Contato | undefined): CamposContato {
  if (!atual) return VAZIO;
  return {
    pk: atual.id,
    nome: atual.nome,
    cargo: atual.cargo,
    setor: atual.setor,
    regiao: atual.regiao,
    responsabilidades: atual.responsabilidades ?? atual.itens.join('\n'),
    telefone: atual.telefone ?? '',
    email: atual.email ?? '',
    user: atual.user ?? null,
    supervisor: atual.supervisor,
    lidera: atual.responde.map((s) => s.id),
  };
}

export default function FormularioContato() {
  const params = useLocalSearchParams<{ id?: string }>();
  const id = Number(params.id) || 0;
  const { data, isPending, isError, error, refetch } = useContatos();
  const atual = useMemo<Contato | undefined>(() => (data && id ? [...data.supervisao, ...data.setores.flatMap((s) => s.contatos)].find((x) => x.id === id) : undefined), [data, id]);
  const naoEdita = data && !data.editor;
  const sumiu = data && id && !atual;
  return (
    <TelaModulo titulo={id ? 'Editar contato' : 'Novo contato'} subtitulo="Contatos do ADM" esqueleto="detalhe" carregando={isPending} erro={isError && !data ? error : undefined} aoAtualizar={() => void refetch()}>
      {naoEdita ? (
        <Texto tom="suave">Só o SUPERADMIN e os gestores dos contatos editam esta lista.</Texto>
      ) : sumiu ? (
        <Texto tom="suave">Este contato não existe mais. Volte e atualize a lista.</Texto>
      ) : data ? (
        <Formulario key={atual?.id ?? 'novo'} data={data} atual={atual} />
      ) : null}
    </TelaModulo>
  );
}

function Formulario({ data, atual }: { data: ListaContatos; atual: Contato | undefined }) {
  const salvar = useSalvarContato();
  const excluir = useExcluirContato();
  const [c, setC] = useState<CamposContato>(() => campos(atual));
  const [ligado, setLigado] = useState<{ nome: string; foto: string | null } | null>(atual?.user ? { nome: atual.ligado ?? atual.nome, foto: atual.foto } : null);
  const [procura, setProcura] = useState('');
  const pessoas = usePessoasCadastro(procura);

  const mudar = <K extends keyof CamposContato>(campo: K, valor: CamposContato[K]) => setC((v) => ({ ...v, [campo]: valor }));

  function gravar() {
    salvar.mutate(c, {
      onSuccess: (r) => {
        Alert.alert('Contatos', r.mensagem);
        router.back();
      },
      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
    });
  }

  function apagar() {
    if (!c.pk) return;
    const pk = c.pk;
    Alert.alert('Excluir o contato?', `${c.nome} sai da lista de contatos do ADM.`, [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Excluir',
        style: 'destructive',
        onPress: () =>
          excluir.mutate(pk, {
            onSuccess: (r) => {
              Alert.alert('Contatos', r.mensagem);
              router.back();
            },
            onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
          }),
      },
    ]);
  }

  return (
    <>
          <Cartao style={{ padding: 16, gap: 12 }}>
            <Campo rotulo="Nome" value={c.nome} onChangeText={(v) => mudar('nome', v)} maxLength={120} />
            <Campo rotulo="Cargo" value={c.cargo} onChangeText={(v) => mudar('cargo', v)} maxLength={120} />
            <Seletor rotulo="Setor" placeholder="Escolha o setor" itens={data.setores.map((s) => ({ id: s.id, nome: s.nome }))} valor={c.setor} aoEscolher={(v) => mudar('setor', v)} />
            <Campo rotulo="Região que atende (opcional)" placeholder="Ex.: Espírito Santo" value={c.regiao} onChangeText={(v) => mudar('regiao', v)} maxLength={80} />
            <Campo rotulo="O que resolve" ajuda="Uma por linha (até 30)." multiline value={c.responsabilidades} onChangeText={(v) => mudar('responsabilidades', v)} style={{ minHeight: 110, textAlignVertical: 'top' }} />
          </Cartao>

          <Cartao style={{ padding: 16, gap: 12 }}>
            <Texto variante="corpoForte">Contato publicado</Texto>
            <Texto variante="legenda" tom="fraco">
              Só aparece o que for digitado aqui. O telefone e o e-mail do cadastro são pessoais e não são usados.
            </Texto>
            <Campo rotulo="WhatsApp" placeholder="(27) 99999-0000" keyboardType="phone-pad" value={c.telefone} onChangeText={(v) => mudar('telefone', v)} maxLength={20} />
            <Campo rotulo="E-mail" placeholder="nome@empresa.com.br" keyboardType="email-address" autoCapitalize="none" autoCorrect={false} value={c.email} onChangeText={(v) => mudar('email', v)} />
          </Cartao>

          <Cartao style={{ padding: 16, gap: 12 }}>
            <View className="flex-row items-center gap-3">
              <View className="flex-1">
                <Texto variante="corpoForte">Mostrar no tópico Supervisão</Texto>
                <Texto variante="legenda" tom="fraco">
                  Aparece primeiro, separado dos setores.
                </Texto>
              </View>
              <Switch value={c.supervisor} onValueChange={(v) => mudar('supervisor', v)} trackColor={{ true: AZUL_CONTATOS }} />
            </View>
            <Texto variante="rotulo" tom="fraco">
              Responde pelos setores
            </Texto>
            <View className="flex-row flex-wrap gap-2">
              {data.setores.map((s) => {
                const marcado = c.lidera.includes(s.id);
                return <Chip key={s.id} rotulo={s.nome} ativo={marcado} onPress={() => mudar('lidera', marcado ? c.lidera.filter((x) => x !== s.id) : [...c.lidera, s.id])} />;
              })}
            </View>
          </Cartao>

          <Cartao style={{ padding: 16, gap: 12 }}>
            <Texto variante="corpoForte">Cadastro no portal</Texto>
            <Texto variante="legenda" tom="fraco">
              Traz a foto. Quem sai da empresa some da lista para quem só consulta.
            </Texto>
            {ligado ? (
              <View className="flex-row items-center gap-3">
                <Avatar nome={ligado.nome} foto={ligado.foto} tamanho={40} />
                <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                  {ligado.nome}
                </Texto>
                <Botao
                  titulo="Desligar"
                  variante="fantasma"
                  tamanho="sm"
                  larguraTotal={false}
                  onPress={() => {
                    mudar('user', null);
                    setLigado(null);
                  }}
                />
              </View>
            ) : (
              <>
                <Campo icone="search" placeholder="Procure pelo nome" value={procura} onChangeText={setProcura} autoCorrect={false} />
                {procura.trim().length >= 2
                  ? (pessoas.data ?? []).map((p) => (
                      <Pressionavel
                        key={p.id}
                        onPress={() => {
                          mudar('user', p.id);
                          setLigado({ nome: p.nome, foto: p.foto });
                          setProcura('');
                        }}
                        accessibilityRole="button"
                        accessibilityLabel={`Ligar a ${p.nome}`}
                        style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 6 }}>
                        <Avatar nome={p.nome} foto={p.foto} tamanho={36} />
                        <View className="flex-1">
                          <Texto variante="corpoForte" numberOfLines={1}>
                            {p.nome}
                          </Texto>
                          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                            {[p.cargo, p.setor].filter(Boolean).join(' · ') || ' '}
                          </Texto>
                        </View>
                      </Pressionavel>
                    ))
                  : null}
                {procura.trim().length >= 2 && pessoas.data && !pessoas.data.length && !pessoas.isFetching ? (
                  <Texto variante="legenda" tom="fraco">
                    Ninguém ativo com esse nome.
                  </Texto>
                ) : null}
              </>
            )}
          </Cartao>

          <Botao titulo="Salvar" icone="checkmark-outline" carregando={salvar.isPending} desativado={!c.nome.trim() || !c.setor} onPress={gravar} />
          {c.pk ? <Botao titulo="Excluir contato" icone="trash-outline" variante="perigo" carregando={excluir.isPending} onPress={apagar} /> : null}
        </>
  );
}
