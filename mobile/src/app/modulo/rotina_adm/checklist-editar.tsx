import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, Switch, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { avisarErro, Folha, numero, SeletorLoja, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Botao, BotaoIcone, Campo, Cartao, EstadoVazio, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { marca } from '@/constants/theme';
import { useEditarChecklist, useMontagem } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';

type Item = { id: number; titulo: string; horario: string | null };

/** "Até que horas": aceita 9, 930, 09:30 → '09:30'; vazio = sem horário; inválido = null. */
function horarioValido(texto: string) {
  const t = texto.trim();
  if (!t) return '';
  const m = t.match(/^(\d{1,2})(?::?(\d{2}))?$/);
  if (!m) return null;
  const h = Number(m[1]);
  const min = Number(m[2] ?? '0');
  if (h > 23 || min > 59) return null;
  return `${String(h).padStart(2, '0')}:${String(min).padStart(2, '0')}`;
}

/** Montar o check-list da loja (Gestor/SUPERADMIN): a própria view web checklist_editar. */
export default function MontarChecklist() {
  const cores = useCores();
  const params = useLocalSearchParams<{ loja?: string }>();
  const [loja, setLoja] = useState<number | null>(numero(params.loja));
  const { data: d, isPending, isError, error, refetch, isRefetching } = useMontagem(loja);
  const editar = useEditarChecklist();
  const lojaId = d?.loja.id ?? null;
  const [titulo, setTitulo] = useState('');
  const [horario, setHorario] = useState('');
  const [editando, setEditando] = useState<Item | null>(null);
  const [tituloEd, setTituloEd] = useState('');
  const [horarioEd, setHorarioEd] = useState('');
  const [origem, setOrigem] = useState<number | null>(null);
  const [substituir, setSubstituir] = useState(false);

  function enviar(campos: Parameters<typeof editar.mutate>[0], depois?: () => void, avisar = true) {
    editar.mutate(campos, {
      onSuccess: (r) => {
        depois?.();
        if (avisar && r.mensagem) Alert.alert('Pronto', r.mensagem);
      },
      onError: (e) => avisarErro(e),
    });
  }

  function adicionar() {
    if (!lojaId) return;
    const h = horarioValido(horario);
    if (h === null) return Alert.alert('Horário inválido', 'Use o formato 09:30 (ou deixe em branco).');
    enviar({ acao: 'adicionar', loja: lojaId, titulo: titulo.trim(), horario: h }, () => {
      setTitulo('');
      setHorario('');
    });
  }

  function salvar() {
    if (!lojaId || !editando) return;
    const h = horarioValido(horarioEd);
    if (h === null) return Alert.alert('Horário inválido', 'Use o formato 09:30 (ou deixe em branco).');
    enviar({ acao: 'salvar', loja: lojaId, item: editando.id, titulo: tituloEd.trim(), horario: h }, () => setEditando(null));
  }

  function remover(item: Item) {
    if (!lojaId) return;
    Alert.alert('Remover item?', `"${item.titulo}" sai do check-list. O histórico de dias anteriores fica.`, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Remover', style: 'destructive', onPress: () => enviar({ acao: 'remover', loja: lojaId, item: item.id }, () => setEditando(null)) },
    ]);
  }

  function copiar() {
    if (!lojaId || !origem) return;
    const nome = d?.lojas.find((l) => l.id === origem)?.nome ?? 'a loja';
    Alert.alert(
      'Copiar check-list?',
      substituir ? `Os itens atuais desta loja saem e entram os de ${nome}.` : `Os itens de ${nome} entram nesta loja (sem repetir os que já existem).`,
      [
        { text: 'Cancelar', style: 'cancel' },
        { text: 'Copiar', onPress: () => enviar({ acao: 'copiar', loja: lojaId, origem, substituir }, () => setOrigem(null)) },
      ],
    );
  }

  return (
    <TelaModulo
      titulo="Montar check-list"
      subtitulo={d ? `${d.loja.nome} · ${d.itens.length} item(ns)` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}>
      {d ? (
        <>
          <SeletorLoja lojas={d.lojas.map((l) => ({ id: l.id, nome: `${l.nome} (${l.itens})` }))} valor={lojaId} aoEscolher={setLoja} />

          <View className="gap-3">
            <TituloSecao titulo="Itens de todo dia" />
            {d.itens.length ? (
              <Cartao style={{ paddingVertical: 4 }}>
                {d.itens.map((it, i) => (
                  <View key={it.id} className="flex-row items-center gap-2" style={{ paddingHorizontal: 12, paddingVertical: 8, borderTopWidth: i ? 1 : 0, borderTopColor: cores.bordaSuave }}>
                    <View className="flex-1 gap-0.5">
                      <Texto variante="corpo">{it.titulo}</Texto>
                      {it.horario ? (
                        <Texto variante="legenda" tom="fraco">
                          até {it.horario}
                        </Texto>
                      ) : null}
                    </View>
                    <BotaoIcone icone="arrow-up" rotulo="Subir" onPress={() => i > 0 && lojaId && enviar({ acao: 'subir', loja: lojaId, item: it.id }, undefined, false)} />
                    <BotaoIcone
                      icone="arrow-down"
                      rotulo="Descer"
                      onPress={() => i < d.itens.length - 1 && lojaId && enviar({ acao: 'descer', loja: lojaId, item: it.id }, undefined, false)}
                    />
                    <BotaoIcone
                      icone="create-outline"
                      rotulo="Editar"
                      onPress={() => {
                        setEditando(it);
                        setTituloEd(it.titulo);
                        setHorarioEd(it.horario ?? '');
                      }}
                    />
                  </View>
                ))}
              </Cartao>
            ) : (
              <EstadoVazio icone="list-outline" titulo="Nenhum item ainda" texto="Adicione abaixo ou copie de outra loja." />
            )}
          </View>

          <Cartao style={{ padding: 16, gap: 12 }}>
            <Texto variante="corpoForte">Novo item</Texto>
            <Campo value={titulo} onChangeText={setTitulo} placeholder="Ex.: Conferir o malote" maxLength={200} rotulo="Item" />
            <Campo value={horario} onChangeText={setHorario} placeholder="09:30 (opcional)" keyboardType="numbers-and-punctuation" maxLength={5} rotulo="Até que horas" />
            <Botao titulo="Adicionar" icone="add" onPress={adicionar} carregando={editar.isPending && editar.variables?.acao === 'adicionar'} desativado={!titulo.trim()} />
          </Cartao>

          <Cartao style={{ padding: 16, gap: 12 }}>
            <Texto variante="corpoForte">Copiar de outra loja</Texto>
            <Seletor
              rotulo="Loja de origem"
              placeholder="Escolha a loja"
              itens={d.lojas.filter((l) => l.id !== lojaId).map((l) => ({ id: l.id, nome: l.nome, detalhe: `${l.itens} item(ns)` }))}
              valor={origem}
              aoEscolher={setOrigem}
            />
            <View className="flex-row items-center justify-between gap-3">
              <Texto variante="legenda" tom="suave" className="flex-1">
                Substituir os itens atuais desta loja
              </Texto>
              <Switch value={substituir} onValueChange={setSubstituir} trackColor={{ true: marca[500], false: cores.superficie3 }} thumbColor="#FFFFFF" />
            </View>
            <Botao titulo="Copiar" icone="copy-outline" variante="secundario" onPress={copiar} desativado={!origem} carregando={editar.isPending && editar.variables?.acao === 'copiar'} />
          </Cartao>
        </>
      ) : null}

      <Folha aberta={!!editando} titulo="Editar item" aoFechar={() => setEditando(null)}>
        <Campo value={tituloEd} onChangeText={setTituloEd} maxLength={200} rotulo="Item" />
        <Campo value={horarioEd} onChangeText={setHorarioEd} placeholder="09:30 (opcional)" keyboardType="numbers-and-punctuation" maxLength={5} rotulo="Até que horas" />
        <Botao titulo="Salvar" icone="checkmark" onPress={salvar} carregando={editar.isPending && editar.variables?.acao === 'salvar'} />
        <Botao titulo="Remover item" icone="trash-outline" variante="perigo" onPress={() => editando && remover(editando)} />
      </Folha>
    </TelaModulo>
  );
}
