/**
 * Peças de formulário do Impulso: data, interruptor, escolha em chips, folha de baixo,
 * escolha de várias pessoas, arquivos do celular e o texto com formatação leve
 * (a mesma marcação da web: **negrito**, *itálico*, listas com "- ").
 */
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { type ComponentRef, type ReactNode, useMemo, useRef, useState } from 'react';
import { Alert, FlatList, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, Switch, type TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Avatar, Botao, Campo, Chip, Icone, type NomeIcone, Pressionavel, Texto } from '@/components/ui';
import { TextoFormatado } from '@/components/ui/texto-formatado';
import { fontes, marca, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { ArquivoLocal, PessoaEscolha } from '@/services/modulos/impulso';
import { comAlfa, tamanhoArquivo } from '@/utils/formatar';

// ── Datas (DD/MM/AAAA na tela, AAAA-MM-DD na API) ─────────────────────────────

export function isoDoDia(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function somarDias(iso: string, dias: number) {
  const [a, m, d] = iso.split('-').map(Number);
  return isoDoDia(new Date(a, m - 1, d + dias));
}

/** "31/12/2026" → "2026-12-31" (vazio se incompleta ou inválida). */
export function isoDaData(texto: string) {
  const m = texto.match(/^(\d{2})\/(\d{2})\/(\d{4})$/);
  if (!m) return '';
  const [, d, mes, a] = m;
  const data = new Date(Number(a), Number(mes) - 1, Number(d));
  if (data.getMonth() !== Number(mes) - 1 || data.getDate() !== Number(d)) return '';
  return `${a}-${mes}-${d}`;
}

export function dataDoIso(iso: string | null | undefined) {
  if (!iso) return '';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

function mascaraData(v: string) {
  const n = v.replace(/\D/g, '').slice(0, 8);
  if (n.length <= 2) return n;
  if (n.length <= 4) return `${n.slice(0, 2)}/${n.slice(2)}`;
  return `${n.slice(0, 2)}/${n.slice(2, 4)}/${n.slice(4)}`;
}

export function CampoData({ rotulo, valor, aoMudar, erro, ajuda, hoje }: { rotulo: string; valor: string; aoMudar: (v: string) => void; erro?: string | null; ajuda?: string; hoje?: string }) {
  const base = hoje ?? isoDoDia(new Date());
  const rapidos = [
    { rotulo: 'Hoje', iso: base },
    { rotulo: 'Amanhã', iso: somarDias(base, 1) },
    { rotulo: 'Em 7 dias', iso: somarDias(base, 7) },
    { rotulo: 'Em 30 dias', iso: somarDias(base, 30) },
  ];
  return (
    <View className="gap-2">
      <Campo
        rotulo={rotulo}
        icone="calendar-outline"
        placeholder="DD/MM/AAAA"
        keyboardType="number-pad"
        maxLength={10}
        value={valor}
        onChangeText={(v) => aoMudar(mascaraData(v))}
        erro={erro}
        ajuda={ajuda}
      />
      <View className="flex-row flex-wrap gap-2">
        {rapidos.map((r) => (
          <Chip key={r.rotulo} rotulo={r.rotulo} ativo={isoDaData(valor) === r.iso} onPress={() => aoMudar(dataDoIso(r.iso))} />
        ))}
      </View>
    </View>
  );
}

// ── Escolhas simples ──────────────────────────────────────────────────────────

export function Interruptor({ rotulo, ajuda, valor, aoMudar, desativado }: { rotulo: string; ajuda?: string; valor: boolean; aoMudar: (v: boolean) => void; desativado?: boolean }) {
  const cores = useCores();
  return (
    <View className="flex-row items-center gap-3" style={{ opacity: desativado ? 0.5 : 1 }}>
      <View className="flex-1">
        <Texto variante="corpoForte">{rotulo}</Texto>
        {ajuda ? (
          <Texto variante="legenda" tom="fraco">
            {ajuda}
          </Texto>
        ) : null}
      </View>
      <Switch value={valor} onValueChange={aoMudar} disabled={desativado} trackColor={{ true: marca[500], false: cores.superficie3 }} thumbColor="#FFFFFF" accessibilityLabel={rotulo} />
    </View>
  );
}

/** Uma opção entre poucas, em chips (prioridade, recorrência, tipo da ideia). */
export function EscolhaEmChips({ rotulo, opcoes, valor, aoEscolher, ajuda }: { rotulo: string; opcoes: { valor: string; rotulo: string }[]; valor: string; aoEscolher: (v: string) => void; ajuda?: string }) {
  return (
    <View className="gap-2">
      <Texto variante="legenda" tom="suave" style={{ fontFamily: fontes.seminegrito, fontSize: 14 }}>
        {rotulo}
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        {opcoes.map((o) => (
          <Chip key={o.valor} rotulo={o.rotulo} ativo={valor === o.valor} onPress={() => aoEscolher(o.valor)} />
        ))}
      </View>
      {ajuda ? (
        <Texto variante="legenda" tom="fraco">
          {ajuda}
        </Texto>
      ) : null}
    </View>
  );
}

/** Duas opções grandes com explicação (pedir aprovação ou não). */
export function OpcaoGrande({ titulo, texto, ativo, onPress, icone }: { titulo: string; texto: string; ativo: boolean; onPress: () => void; icone: NomeIcone }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={onPress}
      vibrar
      escala={0.98}
      accessibilityRole="radio"
      accessibilityState={{ selected: ativo }}
      accessibilityLabel={titulo}
      style={{ flex: 1, padding: 14, gap: 6, borderRadius: raios.md, borderWidth: 1.5, borderColor: ativo ? marca[500] : cores.borda, backgroundColor: ativo ? comAlfa(marca[500], 0.08) : cores.superficie }}>
      <View className="flex-row items-center gap-2">
        <Icone nome={icone} tamanho={18} cor={ativo ? marca[500] : cores.texto3} />
        <Texto variante="corpoForte" className="flex-1">
          {titulo}
        </Texto>
      </View>
      <Texto variante="legenda" tom="fraco">
        {texto}
      </Texto>
    </Pressionavel>
  );
}

/** Aviso dentro do formulário (cor do tom). */
export function Aviso({ cor, icone, children }: { cor: string; icone: NomeIcone; children: ReactNode }) {
  return (
    <View style={{ flexDirection: 'row', gap: 10, padding: 12, borderRadius: raios.md, backgroundColor: comAlfa(cor, 0.12), borderWidth: 1, borderColor: comAlfa(cor, 0.3) }}>
      <Icone nome={icone} tamanho={18} cor={cor} />
      <View className="flex-1">{children}</View>
    </View>
  );
}

// ── Folha de baixo ────────────────────────────────────────────────────────────

export function Folha({ aberta, titulo, aoFechar, children }: { aberta: boolean; titulo: string; aoFechar: () => void; children: ReactNode }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={aberta} transparent animationType="slide" onRequestClose={aoFechar} statusBarTranslucent>
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <Pressable style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.45)' }} onPress={aoFechar} accessibilityLabel="Fechar" />
        <View style={{ maxHeight: '88%', backgroundColor: cores.fundo, borderTopLeftRadius: raios['2xl'], borderTopRightRadius: raios['2xl'], paddingBottom: insets.bottom + 12 }}>
          <View style={{ alignSelf: 'center', width: 40, height: 5, borderRadius: 3, backgroundColor: cores.borda, marginTop: 10 }} />
          <Texto variante="titulo3" style={{ paddingHorizontal: 20, paddingTop: 14, paddingBottom: 6 }}>
            {titulo}
          </Texto>
          <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 14 }} keyboardShouldPersistTaps="handled">
            {children}
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

// ── Várias pessoas ────────────────────────────────────────────────────────────

function semAcento(t: string) {
  return t
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase();
}

export function EscolhaDePessoas({
  pessoas,
  escolhidos,
  aoMudar,
  rotulo,
  acao,
  ajuda,
  maximo,
  carregando,
}: {
  pessoas: PessoaEscolha[];
  escolhidos: number[];
  aoMudar: (ids: number[]) => void;
  rotulo: string;
  acao: string;
  ajuda?: string;
  maximo?: number;
  carregando?: boolean;
}) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const [aberta, setAberta] = useState(false);
  const [busca, setBusca] = useState('');
  const porId = useMemo(() => new Map(pessoas.map((p) => [p.id, p])), [pessoas]);
  const filtradas = useMemo(() => {
    const termo = semAcento(busca.trim());
    if (!termo) return pessoas;
    return pessoas.filter((p) => semAcento(`${p.nome} ${p.setor ?? ''}`).includes(termo));
  }, [busca, pessoas]);
  const marcados = new Set(escolhidos);
  const cheio = maximo != null && escolhidos.length >= maximo;

  function alternar(id: number) {
    if (marcados.has(id)) aoMudar(escolhidos.filter((x) => x !== id));
    else if (!cheio) aoMudar([...escolhidos, id]);
    else Alert.alert('Limite', `Escolha no máximo ${maximo} pessoa(s).`);
  }

  return (
    <View className="gap-2">
      <Texto variante="legenda" tom="suave" style={{ fontFamily: fontes.seminegrito, fontSize: 14 }}>
        {escolhidos.length ? `${rotulo} (${escolhidos.length})` : rotulo}
      </Texto>
      {escolhidos.length ? (
        <View className="flex-row flex-wrap gap-2">
          {escolhidos.map((id) => {
            const p = porId.get(id);
            return (
              <Pressionavel
                key={id}
                onPress={() => alternar(id)}
                accessibilityLabel={`Tirar ${p?.nome ?? 'pessoa'}`}
                style={{ flexDirection: 'row', alignItems: 'center', gap: 6, paddingLeft: 4, paddingRight: 10, height: 32, borderRadius: raios.pilula, backgroundColor: comAlfa(marca[500], 0.12) }}>
                <Avatar nome={p?.nome ?? '?'} tamanho={24} />
                <Texto variante="legenda" numberOfLines={1} style={{ maxWidth: 160, color: marca[600], fontFamily: fontes.seminegrito }}>
                  {p?.nome ?? `#${id}`}
                </Texto>
                <Icone nome="close" tamanho={14} cor={marca[600]} />
              </Pressionavel>
            );
          })}
        </View>
      ) : null}
      <Pressionavel
        onPress={() => setAberta(true)}
        disabled={carregando}
        escala={0.98}
        accessibilityLabel={acao}
        style={{ minHeight: 48, borderRadius: raios.md, borderWidth: 1.5, borderStyle: 'dashed', borderColor: cores.borda, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 8 }}>
        <Icone nome="person-add-outline" tamanho={18} cor={marca[500]} />
        <Texto variante="corpoForte" tom="marca">
          {carregando ? 'Carregando…' : escolhidos.length ? 'Mudar a escolha' : acao}
        </Texto>
      </Pressionavel>
      {ajuda ? (
        <Texto variante="legenda" tom="fraco">
          {ajuda}
        </Texto>
      ) : null}

      <Modal visible={aberta} transparent animationType="slide" onRequestClose={() => setAberta(false)} statusBarTranslucent>
        <View style={{ flex: 1, justifyContent: 'flex-end' }}>
          <Pressable style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(0,0,0,0.45)' }} onPress={() => setAberta(false)} accessibilityLabel="Fechar" />
          <View style={{ height: '85%', backgroundColor: cores.fundo, borderTopLeftRadius: raios['2xl'], borderTopRightRadius: raios['2xl'], paddingBottom: insets.bottom + 8 }}>
            <View style={{ alignSelf: 'center', width: 40, height: 5, borderRadius: 3, backgroundColor: cores.borda, marginTop: 10 }} />
            <View className="flex-row items-center justify-between px-5 pb-2 pt-4">
              <Texto variante="titulo3" className="flex-1" numberOfLines={1}>
                {rotulo}
              </Texto>
              <Pressionavel onPress={() => setAberta(false)} hitSlop={10} accessibilityLabel="Pronto">
                <Texto variante="corpoForte" tom="marca">
                  Pronto
                </Texto>
              </Pressionavel>
            </View>
            <View className="px-5 pb-2">
              <Campo icone="search" placeholder="Buscar pessoa ou setor…" value={busca} onChangeText={setBusca} autoCorrect={false} />
            </View>
            <FlatList
              data={filtradas}
              keyExtractor={(p) => String(p.id)}
              keyboardShouldPersistTaps="handled"
              initialNumToRender={20}
              contentContainerStyle={{ paddingHorizontal: 12, paddingBottom: 12 }}
              ListEmptyComponent={
                <Texto tom="fraco" className="py-8 text-center">
                  Ninguém encontrado.
                </Texto>
              }
              renderItem={({ item }) => {
                const ativo = marcados.has(item.id);
                return (
                  <Pressionavel
                    onPress={() => alternar(item.id)}
                    vibrar
                    escala={0.98}
                    accessibilityRole="checkbox"
                    accessibilityState={{ checked: ativo }}
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 12, paddingVertical: 10, borderRadius: raios.md, backgroundColor: ativo ? comAlfa(marca[500], 0.1) : 'transparent' }}>
                    <Avatar nome={item.nome} tamanho={34} />
                    <View className="flex-1">
                      <Texto variante={ativo ? 'corpoForte' : 'corpo'} numberOfLines={1}>
                        {item.nome}
                      </Texto>
                      {item.setor ? (
                        <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                          {item.setor}
                        </Texto>
                      ) : null}
                    </View>
                    <Icone nome={ativo ? 'checkmark-circle' : 'ellipse-outline'} tamanho={22} cor={ativo ? marca[500] : cores.texto3} />
                  </Pressionavel>
                );
              }}
            />
          </View>
        </View>
      </Modal>
    </View>
  );
}

// ── Arquivos do celular ───────────────────────────────────────────────────────

export async function escolherFotos(camera: boolean, quantas = 1): Promise<ArquivoLocal[]> {
  const permissao = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
  if (!permissao.granted) {
    Alert.alert('Sem permissão', camera ? 'Libere a câmera nas configurações para fotografar.' : 'Libere as fotos nas configurações para anexar.');
    return [];
  }
  const opcoes: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.7, allowsMultipleSelection: !camera && quantas > 1, selectionLimit: quantas };
  const r = camera ? await ImagePicker.launchCameraAsync(opcoes) : await ImagePicker.launchImageLibraryAsync(opcoes);
  if (r.canceled) return [];
  return r.assets.map((a, i) => ({ uri: a.uri, nome: a.fileName ?? `foto-${Date.now()}-${i}.jpg`, tipo: a.mimeType ?? 'image/jpeg', tamanho: a.fileSize }));
}

export async function escolherDocumentos(varios = true, tipos?: string[]): Promise<ArquivoLocal[]> {
  const r = await DocumentPicker.getDocumentAsync({ multiple: varios, copyToCacheDirectory: true, type: tipos ?? '*/*' });
  if (r.canceled) return [];
  return r.assets.map((a) => ({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/octet-stream', tamanho: a.size }));
}

/** Lista de arquivos escolhidos + botões de foto/câmera/arquivo. */
export function ArquivosEscolhidos({
  arquivos,
  aoMudar,
  maximo = 5,
  limiteMb,
  rotulo = 'Anexos',
  ajuda,
  so,
}: {
  arquivos: ArquivoLocal[];
  aoMudar: (a: ArquivoLocal[]) => void;
  maximo?: number;
  limiteMb?: number;
  rotulo?: string;
  ajuda?: string;
  /** Só imagem ou só áudio (foto/áudio da descrição). */
  so?: 'imagem' | 'audio';
}) {
  const cores = useCores();
  const falta = maximo - arquivos.length;

  function juntar(novos: ArquivoLocal[]) {
    if (!novos.length) return;
    const grandes = limiteMb ? novos.filter((a) => (a.tamanho ?? 0) > limiteMb * 1024 * 1024) : [];
    if (grandes.length) Alert.alert('Arquivo grande demais', `Cada arquivo pode ter até ${limiteMb} MB.`);
    aoMudar([...arquivos, ...novos.filter((a) => !grandes.includes(a))].slice(0, maximo));
  }

  return (
    <View className="gap-2">
      <Texto variante="legenda" tom="suave" style={{ fontFamily: fontes.seminegrito, fontSize: 14 }}>
        {rotulo}
      </Texto>
      {arquivos.map((a, i) => (
        <View key={`${a.uri}-${i}`} className="flex-row items-center gap-3" style={{ padding: 10, borderRadius: raios.md, backgroundColor: cores.superficie2 }}>
          <Icone nome={a.tipo.startsWith('image/') ? 'image-outline' : a.tipo.startsWith('audio/') ? 'mic-outline' : 'document-outline'} tamanho={20} cor={marca[500]} />
          <View className="flex-1">
            <Texto variante="legenda" numberOfLines={1} style={{ fontFamily: fontes.seminegrito, color: cores.texto }}>
              {a.nome}
            </Texto>
            {a.tamanho ? (
              <Texto variante="legenda" tom="fraco">
                {tamanhoArquivo(a.tamanho)}
              </Texto>
            ) : null}
          </View>
          <Pressionavel onPress={() => aoMudar(arquivos.filter((_, j) => j !== i))} hitSlop={10} accessibilityLabel={`Tirar ${a.nome}`}>
            <Icone nome="close-circle" tamanho={22} cor={cores.texto3} />
          </Pressionavel>
        </View>
      ))}
      {falta > 0 ? (
        <View className="flex-row flex-wrap gap-2">
          {so !== 'audio' ? (
            <>
              <Botao titulo="Câmera" icone="camera-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void escolherFotos(true).then(juntar)} />
              <Botao titulo="Galeria" icone="images-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void escolherFotos(false, falta).then(juntar)} />
            </>
          ) : null}
          {so !== 'imagem' ? (
            <Botao
              titulo={so === 'audio' ? 'Escolher áudio' : 'Arquivo'}
              icone={so === 'audio' ? 'mic-outline' : 'document-attach-outline'}
              variante="secundario"
              tamanho="sm"
              larguraTotal={false}
              onPress={() => void escolherDocumentos(falta > 1, so === 'audio' ? ['audio/*'] : undefined).then(juntar)}
            />
          ) : null}
        </View>
      ) : null}
      {ajuda ? (
        <Texto variante="legenda" tom="fraco">
          {ajuda}
        </Texto>
      ) : null}
    </View>
  );
}

// ── Texto com formatação leve ────────────────────────────────────────────────

const MARCAS: { icone: NomeIcone; rotulo: string; antes: string; depois: string; linha?: boolean }[] = [
  { icone: 'text', rotulo: 'Negrito', antes: '**', depois: '**' },
  { icone: 'code-slash', rotulo: 'Itálico', antes: '_', depois: '_' },
  { icone: 'list', rotulo: 'Lista', antes: '- ', depois: '', linha: true },
  { icone: 'link', rotulo: 'Link', antes: '[', depois: '](https://)' },
];

/**
 * Campo de texto longo com a barra de formatação do portal (impulso/_editor_formatacao.html):
 * a marcação é guardada como texto e aparece formatada na meta. "Ver como fica" mostra o resultado.
 */
export function CampoFormatado({ rotulo, valor, aoMudar, placeholder, erro }: { rotulo: string; valor: string; aoMudar: (v: string) => void; placeholder?: string; erro?: string | null }) {
  const cores = useCores();
  const campo = useRef<ComponentRef<typeof TextInput>>(null);
  const [selecao, setSelecao] = useState({ start: valor.length, end: valor.length });
  const [ver, setVer] = useState(false);

  function aplicar(m: (typeof MARCAS)[number]) {
    const { start, end } = selecao;
    if (m.linha) {
      const inicio = valor.lastIndexOf('\n', start - 1) + 1;
      aoMudar(`${valor.slice(0, inicio)}${m.antes}${valor.slice(inicio)}`);
    } else {
      const meio = valor.slice(start, end) || (m.rotulo === 'Link' ? 'texto' : m.rotulo.toLowerCase());
      aoMudar(`${valor.slice(0, start)}${m.antes}${meio}${m.depois}${valor.slice(end)}`);
    }
    campo.current?.focus();
  }

  return (
    <View className="gap-2">
      <Campo
        ref={campo}
        rotulo={rotulo}
        multiline
        placeholder={placeholder}
        value={valor}
        onChangeText={aoMudar}
        onSelectionChange={(e) => setSelecao(e.nativeEvent.selection)}
        erro={erro}
      />
      <View className="flex-row flex-wrap items-center gap-2">
        {MARCAS.map((m) => (
          <Pressionavel
            key={m.rotulo}
            onPress={() => aplicar(m)}
            accessibilityLabel={m.rotulo}
            style={{ height: 34, paddingHorizontal: 10, borderRadius: raios.sm, borderWidth: 1, borderColor: cores.borda, flexDirection: 'row', alignItems: 'center', gap: 4 }}>
            <Icone nome={m.icone} tamanho={15} cor={cores.texto2} />
            <Texto variante="legenda" tom="suave">
              {m.rotulo}
            </Texto>
          </Pressionavel>
        ))}
        <Pressionavel onPress={() => setVer(!ver)} accessibilityLabel="Ver como fica" style={{ height: 34, paddingHorizontal: 10, justifyContent: 'center' }}>
          <Texto variante="legenda" tom="marca" style={{ fontFamily: fontes.seminegrito }}>
            {ver ? 'Esconder' : 'Ver como fica'}
          </Texto>
        </Pressionavel>
      </View>
      {ver && valor.trim() ? (
        <View style={{ padding: 12, borderRadius: raios.md, backgroundColor: cores.superficie2 }}>
          <TextoFormatado texto={valor} />
        </View>
      ) : null}
    </View>
  );
}
