import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, Switch, View } from 'react-native';

import { confirmar, ir, Pilulas, Resultado } from '@/components/modulos/checklists/gestao';
import { COR_CHECKLIST, Faixa } from '@/components/modulos/checklists/pecas';
import { EsqueletoBloco } from '@/components/modulos/comum';
import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Campo, Cartao, EstadoErro, Icone, Pressionavel, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useAcaoGestao, useModelo, useModelos } from '@/hooks/modulos/checklists';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { type ArquivoLocal, type CamposModelo, checklists, type MaterialNovo, type Modelo, type TipoTarefa } from '@/services/modulos/checklists';

const TIPOS: { valor: TipoTarefa; rotulo: string }[] = [
  { valor: 'normal', rotulo: 'Tarefa' },
  { valor: 'yes_no', rotulo: 'Sim/Não' },
  { valor: 'dropdown', rotulo: 'Sim/Não/Não se aplica' },
];

type TarefaForm = {
  chave: string;
  titulo: string;
  descricao: string;
  tipo: TipoTarefa;
  pontos: string;
  obrigatoria: boolean;
  materiais: { tipo: string; titulo: string }[];
  novos: { tipo: MaterialNovo['tipo']; arquivo: ArquivoLocal }[];
};

let sequencia = 0;
const novaChave = () => `t${++sequencia}`;
const tarefaVazia = (): TarefaForm => ({ chave: novaChave(), titulo: '', descricao: '', tipo: 'normal', pontos: '0', obrigatoria: true, materiais: [], novos: [] });

/** Criar, editar ou duplicar um modelo (create_template / edit_template da web). */
export default function ModeloTela() {
  const { id, duplicar } = useLocalSearchParams<{ id?: string; duplicar?: string }>();
  const numero = Number(id || 0);
  const consulta = useModelo(numero);
  const lista = useModelos({});
  const setores = consulta.data?.setores?.length ? consulta.data.setores : (lista.data?.pages[0]?.setores ?? []);

  if (numero && consulta.isPending) {
    return (
      <Tela>
        <BarraDetalhe />
        <View className="gap-4 p-5">
          <EsqueletoBloco linhas={3} />
          <EsqueletoBloco linhas={5} />
        </View>
      </Tela>
    );
  }
  if (numero && (consulta.isError || !consulta.data)) {
    return (
      <Tela>
        <BarraDetalhe />
        <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
      </Tela>
    );
  }
  return <Formulario key={`${numero}-${duplicar ?? ''}`} modelo={consulta.data ?? null} copia={duplicar === '1'} setores={setores} />;
}

function Formulario({ modelo, copia, setores }: { modelo: Modelo | null; copia: boolean; setores: { id: number; nome: string }[] }) {
  const cores = useCores();
  const editando = !!modelo && !copia;
  const [nome, setNome] = useState(modelo ? (copia ? `Cópia de ${modelo.nome}` : modelo.nome) : '');
  const [descricao, setDescricao] = useState(modelo?.descricao ?? '');
  const [setor, setSetor] = useState<number | null>(modelo?.setor_id ?? null);
  const [ativo, setAtivo] = useState(copia ? true : (modelo?.ativo ?? true));
  const [tarefas, setTarefas] = useState<TarefaForm[]>(() =>
    modelo?.tarefas.length
      ? modelo.tarefas.map((t) => ({
          chave: novaChave(),
          titulo: t.titulo,
          descricao: t.descricao,
          tipo: t.tipo,
          pontos: String(t.pontos ?? 0),
          obrigatoria: t.obrigatoria,
          materiais: copia ? [] : (t.materiais ?? []),
          novos: [],
        }))
      : [tarefaVazia()],
  );
  const [aviso, setAviso] = useState<string | null>(null);
  const salvar = useAcaoGestao(({ campos, materiais }: { campos: CamposModelo; materiais: MaterialNovo[] }) => checklists.salvarModelo(editando && modelo ? modelo.id : null, campos, materiais));
  const excluir = useAcaoGestao((pk: number) => checklists.excluirModelo(pk));
  const somenteLeitura = !!modelo && !modelo.pode_editar;

  function mudar(chave: string, parcial: Partial<TarefaForm>) {
    setTarefas((atual) => atual.map((t) => (t.chave === chave ? { ...t, ...parcial } : t)));
  }

  function mover(i: number, delta: number) {
    setTarefas((atual) => {
      const j = i + delta;
      if (j < 0 || j >= atual.length) return atual;
      const novo = [...atual];
      [novo[i], novo[j]] = [novo[j], novo[i]];
      return novo;
    });
  }

  async function anexar(t: TarefaForm, tipo: MaterialNovo['tipo']) {
    let arquivos: ArquivoLocal[] = [];
    if (tipo === 'documents') {
      const r = await DocumentPicker.getDocumentAsync({ multiple: true, copyToCacheDirectory: true });
      if (r.canceled) return;
      arquivos = r.assets.map((a) => ({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/octet-stream' }));
    } else {
      const permissao = await ImagePicker.requestMediaLibraryPermissionsAsync();
      if (!permissao.granted) {
        Alert.alert('Sem permissão', 'Libere as fotos nas configurações para anexar.');
        return;
      }
      const r = await ImagePicker.launchImageLibraryAsync({ mediaTypes: [tipo === 'images' ? 'images' : 'videos'], quality: 0.7, allowsMultipleSelection: true, selectionLimit: 10 });
      if (r.canceled) return;
      arquivos = r.assets.map((a, i) => ({
        uri: a.uri,
        nome: a.fileName || `instrucao-${Date.now()}-${i}.${tipo === 'images' ? 'jpg' : 'mp4'}`,
        tipo: a.mimeType ?? (tipo === 'images' ? 'image/jpeg' : 'video/mp4'),
      }));
    }
    mudar(t.chave, { novos: [...t.novos, ...arquivos.map((arquivo) => ({ tipo, arquivo }))] });
  }

  function enviar(confirmado = false) {
    const validas = tarefas.filter((t) => t.titulo.trim());
    if (!nome.trim() || !setor) return setAviso('Nome e setor são obrigatórios.');
    if (!validas.length) return setAviso('Inclua pelo menos uma tarefa com título.');
    setAviso(null);
    const perdeRespostas = modelo?.uso.respostas_gravadas ?? 0;
    const perdeMateriais = tarefas.reduce((n, t) => n + t.materiais.length, 0) || (modelo?.tarefas.reduce((n, t) => n + (t.materiais?.length ?? 0), 0) ?? 0);
    if (editando && !confirmado && (perdeRespostas || perdeMateriais)) {
      const partes = [
        perdeRespostas ? `${perdeRespostas} resposta${perdeRespostas > 1 ? 's' : ''} já gravada${perdeRespostas > 1 ? 's' : ''} nas tarefas deste modelo` : null,
        perdeMateriais ? `${perdeMateriais} material(is) de instrução` : null,
      ].filter(Boolean);
      confirmar(
        'Salvar recria as tarefas',
        `Como no portal, salvar apaga as tarefas e cria de novo. Vão junto: ${partes.join(' e ')}. Se quiser só mudar o nome ou desativar, isso também recria as tarefas.`,
        'Salvar mesmo assim',
        () => enviar(true),
        true,
      );
      return;
    }
    const campos: CamposModelo = {
      nome: nome.trim(),
      descricao: descricao.trim(),
      setor,
      ativo,
      confirmar: confirmado || undefined,
      tarefas: validas.map((t) => ({ titulo: t.titulo.trim(), descricao: t.descricao.trim(), tipo: t.tipo, pontos: Math.max(0, parseInt(t.pontos, 10) || 0), obrigatoria: t.obrigatoria })),
    };
    const materiais: MaterialNovo[] = validas.flatMap((t, i) => t.novos.map((n) => ({ tarefa: i, tipo: n.tipo, arquivo: n.arquivo })));
    salvar.mutate(
      { campos, materiais },
      {
        onSuccess: () => router.back(),
      },
    );
  }

  function apagar() {
    if (!modelo) return;
    const ativas = modelo.uso.atribuicoes_ativas;
    if (ativas) {
      Alert.alert('Não dá para excluir', `Este modelo tem ${ativas} atribuição(ões) ativa(s). Desative o modelo primeiro (regra do portal).`);
      return;
    }
    confirmar('Excluir modelo?', `"${modelo.nome}" e todo o histórico dele (execuções antigas) somem. Não tem volta.`, 'Excluir', () =>
      excluir.mutate(modelo.id, { onSuccess: () => router.back() }),
      true,
    );
  }

  return (
    <Tela>
      <BarraDetalhe
        titulo={editando ? 'Editar modelo' : copia ? 'Duplicar modelo' : 'Novo modelo'}
        direita={
          editando && modelo?.pode_editar ? (
            <BotaoIcone icone="copy-outline" rotulo="Duplicar este modelo" onPress={() => ir('/modulo/checklists/gestao/modelo', { id: String(modelo.id), duplicar: '1' })} />
          ) : undefined
        }
      />
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 0, gap: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
          <CabecalhoGrande titulo={editando ? 'Editar modelo' : copia ? 'Duplicar modelo' : 'Novo modelo'} subtitulo={modelo && editando ? `${modelo.uso.atribuicoes_ativas} atribuição(ões) ativa(s)` : undefined} />
          {copia ? <Faixa icone="information-circle-outline" texto="A cópia leva as tarefas; os materiais de instrução não vão junto (anexe de novo se precisar)." cor={estado.info} /> : null}
          {somenteLeitura ? <Faixa icone="lock-closed-outline" texto="Só a administração de checklists edita modelos." cor={estado.alerta} /> : null}

          <Campo rotulo="Nome" value={nome} onChangeText={setNome} maxLength={200} editable={!somenteLeitura} />
          <Campo rotulo="Descrição" value={descricao} onChangeText={setDescricao} multiline editable={!somenteLeitura} />
          <Seletor rotulo="Setor" placeholder="Escolha o setor" itens={setores} valor={setor} aoEscolher={setSetor} desativado={somenteLeitura} carregando={!setores.length} />
          {editando ? (
            <View className="flex-row items-center gap-3">
              <Texto className="flex-1">Ativo</Texto>
              <Switch value={ativo} onValueChange={setAtivo} disabled={somenteLeitura} trackColor={{ true: COR_CHECKLIST }} />
            </View>
          ) : null}

          <Texto variante="rotulo" tom="fraco">{`Tarefas (${tarefas.length})`}</Texto>
          {tarefas.map((t, i) => (
            <Cartao key={t.chave} style={{ padding: 14, gap: 12 }}>
              <View className="flex-row items-center gap-2">
                <Texto variante="corpoForte" className="flex-1">{`Tarefa ${i + 1}`}</Texto>
                {!somenteLeitura ? (
                  <>
                    <BotaoIcone icone="arrow-up" rotulo="Subir" onPress={() => mover(i, -1)} />
                    <BotaoIcone icone="arrow-down" rotulo="Descer" onPress={() => mover(i, 1)} />
                    <BotaoIcone icone="trash-outline" rotulo="Remover tarefa" onPress={() => setTarefas((a) => (a.length > 1 ? a.filter((x) => x.chave !== t.chave) : [tarefaVazia()]))} />
                  </>
                ) : null}
              </View>
              <Campo rotulo="Título" value={t.titulo} onChangeText={(v) => mudar(t.chave, { titulo: v })} maxLength={200} editable={!somenteLeitura} />
              <Campo rotulo="Descrição (opcional)" value={t.descricao} onChangeText={(v) => mudar(t.chave, { descricao: v })} multiline editable={!somenteLeitura} />
              <Pilulas opcoes={TIPOS} valor={t.tipo} aoEscolher={(v) => !somenteLeitura && mudar(t.chave, { tipo: v })} />
              <View className="flex-row items-end gap-3">
                <View style={{ width: 110 }}>
                  <Campo rotulo="Pontos" value={t.pontos} onChangeText={(v) => mudar(t.chave, { pontos: v.replace(/\D/g, '') })} keyboardType="number-pad" maxLength={5} editable={!somenteLeitura} />
                </View>
                <View className="flex-1 flex-row items-center justify-end gap-2" style={{ height: 52 }}>
                  <Texto variante="legenda" tom="suave">
                    Obrigatória
                  </Texto>
                  <Switch value={t.obrigatoria} onValueChange={(v) => mudar(t.chave, { obrigatoria: v })} disabled={somenteLeitura} trackColor={{ true: COR_CHECKLIST }} />
                </View>
              </View>
              {t.materiais.length ? (
                <Texto variante="legenda" tom="fraco">{`Materiais atuais: ${t.materiais.map((m) => m.titulo).join(', ')}`}</Texto>
              ) : null}
              {t.novos.length ? (
                <View className="gap-1">
                  {t.novos.map((n, k) => (
                    <Pressionavel
                      key={`${n.arquivo.uri}-${k}`}
                      onPress={() => mudar(t.chave, { novos: t.novos.filter((_, x) => x !== k) })}
                      accessibilityLabel={`Tirar ${n.arquivo.nome}`}
                      style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                      <Icone nome={n.tipo === 'images' ? 'image-outline' : n.tipo === 'videos' ? 'videocam-outline' : 'document-outline'} tamanho={16} cor={cores.texto2} />
                      <Texto variante="legenda" tom="suave" className="flex-1" numberOfLines={1}>
                        {n.arquivo.nome}
                      </Texto>
                      <Icone nome="close-circle" tamanho={16} cor={cores.texto3} />
                    </Pressionavel>
                  ))}
                </View>
              ) : null}
              {!somenteLeitura ? (
                <View className="flex-row gap-2">
                  <View className="flex-1">
                    <Botao titulo="Imagem" icone="image-outline" variante="secundario" tamanho="sm" onPress={() => void anexar(t, 'images')} />
                  </View>
                  <View className="flex-1">
                    <Botao titulo="Vídeo" icone="videocam-outline" variante="secundario" tamanho="sm" onPress={() => void anexar(t, 'videos')} />
                  </View>
                  <View className="flex-1">
                    <Botao titulo="Arquivo" icone="document-outline" variante="secundario" tamanho="sm" onPress={() => void anexar(t, 'documents')} />
                  </View>
                </View>
              ) : null}
            </Cartao>
          ))}
          {!somenteLeitura ? <Botao titulo="Adicionar tarefa" icone="add" variante="secundario" onPress={() => setTarefas((a) => [...a, tarefaVazia()])} /> : null}

          {aviso ? <Resultado texto={aviso} erro /> : null}
          {salvar.isError ? <Resultado texto={mensagemDoErro(salvar.error)} erro /> : null}
          {excluir.isError ? <Resultado texto={mensagemDoErro(excluir.error)} erro /> : null}
          {!somenteLeitura ? (
            <Botao titulo={salvar.isPending ? 'Salvando…' : 'Salvar modelo'} icone="checkmark" tamanho="lg" carregando={salvar.isPending} onPress={() => enviar()} />
          ) : null}
          {editando && modelo?.pode_editar ? (
            <Botao titulo="Excluir modelo" icone="trash-outline" variante="perigo" carregando={excluir.isPending} onPress={apagar} />
          ) : null}
        </ScrollView>
      </KeyboardAvoidingView>
    </Tela>
  );
}
