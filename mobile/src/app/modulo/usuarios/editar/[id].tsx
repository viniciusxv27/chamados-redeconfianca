/**
 * Editar colaborador — a parte de lotação e situação da edição da web (/users/manage/users/<id>/edit/):
 * e-mail, telefone, cargo, hierarquia (até a sua), setor principal, setores, situação (ativar,
 * desativar, afastar, férias), grupos de comunicação, senha e foto. A ficha completa (documentos,
 * endereço, dependentes, liberações) abre a página do portal dentro do app.
 */
import * as Haptics from 'expo-haptics';
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { AvisoErro, AvisoOk, escolherArquivos, Folha } from '@/components/chamados/folha';
import { CampoEmpresa } from '@/components/modulos/usuarios/empresa';
import { EsqueletoBloco } from '@/components/modulos/comum';
import { dataCurta, dataIso, mascaraData } from '@/components/modulos/usuarios/pecas';
import { BarraDetalhe, Botao, Campo, Cartao, Chip, EstadoErro, Icone, Pressionavel, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useEdicaoUsuario, useEditarUsuario, useFotoDeOutro, useGrupoDaPessoa, useSenhaDeOutro } from '@/hooks/modulos/usuarios';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { EdicaoUsuario, SituacaoUsuario } from '@/services/modulos/usuarios';
import { abrirNoPortal } from '@/utils/links';

export default function EditarUsuario() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const edicao = useEdicaoUsuario(numero);
  return (
    <Tela>
      <BarraDetalhe titulo="Editar colaborador" />
      {edicao.isPending ? (
        <View className="gap-4 p-5">
          <EsqueletoBloco linhas={4} />
          <EsqueletoBloco linhas={4} />
        </View>
      ) : edicao.isError || !edicao.data ? (
        <EstadoErro mensagem={mensagemDoErro(edicao.error)} aoTentar={edicao.refetch} />
      ) : (
        <Formulario id={numero} e={edicao.data} />
      )}
    </Tela>
  );
}

function Formulario({ id, e }: { id: number; e: EdicaoUsuario }) {
  const cores = useCores();
  const editar = useEditarUsuario(id);
  const grupo = useGrupoDaPessoa(id);
  const foto = useFotoDeOutro(id);
  const [v, setV] = useState(() => ({
    ...e.valores,
    retorno: dataCurta(e.valores.retorno_afastamento) ?? '',
    feriasDe: dataCurta(e.valores.ferias_inicio) ?? '',
    feriasAte: dataCurta(e.valores.ferias_fim) ?? '',
    empresa: e.valores.empresa_contratacao ?? '',
  }));
  const [aviso, setAviso] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [senhaAberta, setSenhaAberta] = useState(false);
  const travado = !e.pode_editar;
  const hierarquias = e.opcoes.hierarquias.map((h, i) => ({ id: i + 1, nome: h.rotulo, valor: h.valor }));
  const cargos = e.opcoes.cargos.map((c, i) => ({ id: i + 1, nome: c }));

  function mudar(parte: Partial<typeof v>) {
    setV((a) => ({ ...a, ...parte }));
    setErro(null);
  }

  function salvar() {
    const retorno = dataIso(v.retorno);
    const de = dataIso(v.feriasDe);
    const ate = dataIso(v.feriasAte);
    if (retorno === null || de === null || ate === null) {
      setErro('Use as datas no formato DD/MM/AAAA.');
      return;
    }
    editar.mutate(
      {
        email: v.email.trim(),
        telefone: v.telefone.trim(),
        cargo: v.cargo,
        hierarquia: v.hierarquia,
        setor: v.setor,
        setores: v.setores,
        situacao: v.situacao,
        motivo_inativacao: v.motivo_inativacao,
        motivo_afastamento: v.motivo_afastamento,
        retorno_afastamento: retorno,
        ferias_inicio: de,
        ferias_fim: ate,
        ...(e.valores.empresa_contratacao !== undefined ? { empresa_contratacao: v.empresa.trim() } : {}),
      },
      {
        onSuccess: (r) => {
          setAviso(r.mensagem ?? 'Salvo.');
          if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        },
        onError: (x) => setErro(mensagemDoErro(x)),
      },
    );
  }

  async function trocarFoto() {
    const [arquivo] = await escolherArquivos('fotos', { multiplos: false, limite: 1 });
    if (arquivo) foto.mutate(arquivo, { onSuccess: () => setAviso('Foto trocada.'), onError: (x) => Alert.alert('Não deu', mensagemDoErro(x)) });
  }

  return (
    <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        {travado ? (
          <Cartao style={{ padding: 14, flexDirection: 'row', gap: 10, alignItems: 'center', borderColor: `${estado.alerta}55` }}>
            <Icone nome="lock-closed" tamanho={18} cor={estado.alerta} />
            <Texto variante="legenda" className="flex-1">
              {e.motivo}
            </Texto>
          </Cartao>
        ) : null}
        <AvisoOk mensagem={aviso} />

        <Cartao style={{ padding: 16, gap: 14 }}>
          <Texto variante="rotulo" tom="suave">
            Contato
          </Texto>
          <Campo rotulo="E-mail (login)" value={v.email} onChangeText={(email) => mudar({ email })} keyboardType="email-address" autoCapitalize="none" editable={!travado} />
          <Campo rotulo="Telefone" value={v.telefone} onChangeText={(telefone) => mudar({ telefone })} keyboardType="phone-pad" editable={!travado} />
          <CampoEmpresa valor={v.empresa} aoMudar={(empresa) => mudar({ empresa })} sugestoes={e.opcoes.empresas_contratacao ?? []} editavel={!travado} />
        </Cartao>

        <Cartao style={{ padding: 16, gap: 14 }}>
          <Texto variante="rotulo" tom="suave">
            Lotação
          </Texto>
          <Seletor rotulo="Cargo" placeholder="Sem cargo" itens={cargos} valor={cargos.find((c) => c.nome === v.cargo)?.id ?? null} aoEscolher={(i) => mudar({ cargo: cargos[i - 1]?.nome ?? '' })} desativado={travado} />
          <Seletor
            rotulo="Hierarquia"
            placeholder="Escolha"
            itens={hierarquias}
            valor={hierarquias.find((h) => h.valor === v.hierarquia)?.id ?? null}
            aoEscolher={(i) => mudar({ hierarquia: hierarquias[i - 1]?.valor ?? v.hierarquia })}
            desativado={travado}
          />
          <Seletor rotulo="Setor principal (loja)" placeholder="Sem setor" itens={e.opcoes.setores} valor={v.setor} aoEscolher={(setor) => mudar({ setor, setores: v.setores.includes(setor) ? v.setores : [...v.setores, setor] })} desativado={travado} />
          <View style={{ gap: 8 }}>
            <Texto variante="legenda" tom="suave">
              Outros setores (o que a pessoa enxerga)
            </Texto>
            <View className="flex-row flex-wrap gap-2">
              {v.setores.map((sid) => {
                const nome = e.opcoes.setores.find((s) => s.id === sid)?.nome ?? `#${sid}`;
                return <Chip key={sid} rotulo={`${nome}  ✕`} ativo onPress={() => !travado && mudar({ setores: v.setores.filter((x) => x !== sid) })} />;
              })}
            </View>
            {!travado ? <Seletor rotulo="Adicionar setor" placeholder="Escolha um setor" itens={e.opcoes.setores.filter((s) => !v.setores.includes(s.id))} valor={null} aoEscolher={(sid) => mudar({ setores: [...v.setores, sid] })} /> : null}
          </View>
        </Cartao>

        <Cartao style={{ padding: 16, gap: 14 }}>
          <Texto variante="rotulo" tom="suave">
            Situação
          </Texto>
          <View className="flex-row flex-wrap gap-2">
            {e.opcoes.situacoes.map((s) => (
              <Chip key={s.valor} rotulo={s.rotulo} ativo={v.situacao === s.valor} onPress={() => !travado && mudar({ situacao: s.valor as SituacaoUsuario })} />
            ))}
          </View>
          <Texto variante="legenda" tom="fraco">
            Inativo não entra no portal nem no app; ativo, afastado e de férias entram.
          </Texto>
          {v.situacao === 'INATIVO' ? <Campo rotulo="Motivo da inativação" value={v.motivo_inativacao} onChangeText={(motivo_inativacao) => mudar({ motivo_inativacao })} editable={!travado} /> : null}
          {v.situacao === 'AFASTADO' ? (
            <>
              <Campo rotulo="Motivo do afastamento" value={v.motivo_afastamento} onChangeText={(motivo_afastamento) => mudar({ motivo_afastamento })} editable={!travado} />
              <Campo rotulo="Retorno previsto (DD/MM/AAAA)" value={v.retorno} onChangeText={(t) => mudar({ retorno: mascaraData(t) })} keyboardType="number-pad" editable={!travado} />
            </>
          ) : null}
          {v.situacao === 'FERIAS' ? (
            <View className="flex-row gap-3">
              <View className="flex-1">
                <Campo rotulo="Início" placeholder="DD/MM/AAAA" value={v.feriasDe} onChangeText={(t) => mudar({ feriasDe: mascaraData(t) })} keyboardType="number-pad" editable={!travado} />
              </View>
              <View className="flex-1">
                <Campo rotulo="Fim" placeholder="DD/MM/AAAA" value={v.feriasAte} onChangeText={(t) => mudar({ feriasAte: mascaraData(t) })} keyboardType="number-pad" editable={!travado} />
              </View>
            </View>
          ) : null}
        </Cartao>

        <AvisoErro mensagem={erro} />
        {!travado ? <Botao titulo="Salvar alterações" icone="checkmark" tamanho="lg" onPress={salvar} carregando={editar.isPending} /> : null}

        <Cartao style={{ padding: 16, gap: 12 }}>
          <Texto variante="rotulo" tom="suave">
            Grupos de comunicação
          </Texto>
          {e.grupos.map((g) => (
            <View key={g.id} className="flex-row items-center gap-3">
              <Icone nome="people-outline" tamanho={18} cor={cores.texto2} />
              <View className="flex-1">
                <Texto variante="corpoForte">{g.nome}</Texto>
                {g.pelo_cargo ? (
                  <Texto variante="legenda" tom="fraco">
                    Entrou pelo cargo
                  </Texto>
                ) : null}
              </View>
              {!travado ? (
                <Pressionavel onPress={() => grupo.mutate({ grupo: g.id, acao: 'remover' }, { onError: (x) => Alert.alert('Não deu', mensagemDoErro(x)) })} hitSlop={8} accessibilityLabel={`Tirar de ${g.nome}`}>
                  <Icone nome="remove-circle-outline" tamanho={22} cor={estado.perigo} />
                </Pressionavel>
              ) : null}
            </View>
          ))}
          {!e.grupos.length ? <Texto tom="fraco">Em nenhum grupo.</Texto> : null}
          {!travado && e.grupos_para_adicionar.length ? (
            <Seletor rotulo="Pôr em um grupo" placeholder="Escolha o grupo" itens={e.grupos_para_adicionar} valor={null} aoEscolher={(gid) => grupo.mutate({ grupo: gid, acao: 'adicionar' }, { onError: (x) => Alert.alert('Não deu', mensagemDoErro(x)) })} />
          ) : null}
        </Cartao>

        <View style={{ gap: 10 }}>
          {e.pode_trocar_senha ? <Botao titulo="Trocar a senha da pessoa" variante="secundario" icone="key-outline" onPress={() => setSenhaAberta(true)} /> : null}
          {e.pode_trocar_foto ? <Botao titulo="Trocar a foto" variante="secundario" icone="camera-outline" onPress={() => void trocarFoto()} carregando={foto.isPending} /> : null}
          <Botao titulo="Ficha completa no portal" variante="fantasma" icone="document-text-outline" onPress={() => abrirNoPortal(e.url_ficha_completa, 'Ficha do colaborador')} />
        </View>
      </ScrollView>
      <FolhaSenha key={String(senhaAberta)} id={id} aberta={senhaAberta} aoFechar={() => setSenhaAberta(false)} aoTrocar={(m) => setAviso(m)} />
    </KeyboardAvoidingView>
  );
}

function FolhaSenha({ id, aberta, aoFechar, aoTrocar }: { id: number; aberta: boolean; aoFechar: () => void; aoTrocar: (m: string) => void }) {
  const senha = useSenhaDeOutro(id);
  const [nova, setNova] = useState('');
  const [confirmacao, setConfirmacao] = useState('');
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Nova senha da pessoa"
      subtitulo="Mínimo de 6 caracteres. Passe a senha para a pessoa por um canal seguro."
      acao={{
        titulo: 'Trocar senha',
        carregando: senha.isPending,
        desativado: !nova || !confirmacao,
        onPress: () =>
          senha.mutate(
            { nova, confirmacao },
            {
              onSuccess: (r) => {
                aoFechar();
                aoTrocar(r.mensagem ?? 'Senha alterada.');
              },
            },
          ),
      }}>
      <Campo rotulo="Nova senha" value={nova} onChangeText={setNova} senha autoCapitalize="none" />
      <Campo rotulo="Confirme" value={confirmacao} onChangeText={setConfirmacao} senha autoCapitalize="none" />
      <AvisoErro mensagem={senha.isError ? mensagemDoErro(senha.error) : null} />
    </Folha>
  );
}
