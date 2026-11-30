import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, Switch, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { enderecosEmTexto } from '@/components/modulos/email/pecas';
import { BarraDetalhe, Botao, Campo, EsqueletoDetalhe, EstadoErro, Icone, type NomeIcone, Pressionavel, Tela, Texto } from '@/components/ui';
import { estado as corEstado, marca, raios } from '@/constants/theme';
import { useContatos, useEnviar, useEstadoEmail, useMensagem, useRascunho, useVigiarReconexao } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { ArquivoEmail, DadosEnvio, ModoEscrever } from '@/services/modulos/email';
import { comAlfa, tamanhoArquivo } from '@/utils/formatar';

/** Os anexos de um envio passam pelo Postfix (SIZE 10 MB): o portal limita a 7 MB (webmail/cliente.py LIMITE_ENVIO). */
const LIMITE_ENVIO = 7 * 1024 * 1024;
const TITULO: Record<ModoEscrever, string> = { novo: 'Novo e-mail', responder: 'Responder', responder_todos: 'Responder a todos', encaminhar: 'Encaminhar' };

type CampoEndereco = 'para' | 'cc' | 'cco';

type Inicial = { para: string; cc: string; assunto: string; texto: string; assinatura: boolean; encaminhados: string[]; rascunhoId: string | null };

/** Escrever, responder, responder a todos, encaminhar e continuar rascunho. */
export default function Escrever() {
  const p = useLocalSearchParams<{ modo?: string; pasta?: string; uid?: string; para?: string; assunto?: string; rascunho_pasta?: string; rascunho_uid?: string }>();
  const modo: ModoEscrever = (['responder', 'responder_todos', 'encaminhar'] as const).find((m) => m === p.modo) ?? 'novo';
  const uidOriginal = modo !== 'novo' ? Number(p.uid) || 0 : 0;
  const pastaOriginal = p.pasta || 'INBOX';
  const rascunhoUid = Number(p.rascunho_uid) || 0;
  const original = useMensagem(pastaOriginal, uidOriginal, false);
  const rascunhoAberto = useMensagem(p.rascunho_pasta || 'Drafts', rascunhoUid, false);
  useVigiarReconexao(original.error ?? rascunhoAberto.error);

  const carregando = (uidOriginal > 0 && original.isPending) || (rascunhoUid > 0 && rascunhoAberto.isPending);
  const erroCarga = (uidOriginal > 0 && original.error) || (rascunhoUid > 0 && rascunhoAberto.error) || null;
  const titulo = rascunhoUid ? 'Rascunho' : TITULO[modo];
  if (carregando || erroCarga) {
    return (
      <Tela>
        <BarraDetalhe titulo={titulo} />
        {carregando ? (
          <View className="px-5">
            <EsqueletoDetalhe />
          </View>
        ) : (
          <EstadoErro mensagem={mensagemDoErro(erroCarga)} aoTentar={() => void (uidOriginal ? original.refetch() : rascunhoAberto.refetch())} />
        )}
      </Tela>
    );
  }

  // Responder/encaminhar: destinatários, assunto e anexos da mensagem (a mesma regra da web, vinda do servidor).
  let inicial: Inicial = { para: p.para ?? '', cc: '', assunto: p.assunto ?? '', texto: '', assinatura: true, encaminhados: [], rascunhoId: null };
  if (uidOriginal && original.data) {
    const r = original.data.respostas[modo === 'novo' ? 'responder' : modo];
    inicial = { ...inicial, para: enderecosEmTexto(r.para), cc: enderecosEmTexto(r.cc), assunto: r.assunto, encaminhados: modo === 'encaminhar' ? original.data.anexos.map((a) => a.nome) : [] };
  } else if (rascunhoUid && rascunhoAberto.data) {
    const m = rascunhoAberto.data;
    inicial = { ...inicial, para: enderecosEmTexto(m.para), cc: enderecosEmTexto(m.cc), assunto: m.assunto === '(sem assunto)' ? '' : m.assunto, texto: m.texto, assinatura: false, rascunhoId: String(rascunhoUid) };
  }
  return (
    <Tela>
      <BarraDetalhe titulo={titulo} />
      <Formulario modo={modo} pastaOriginal={pastaOriginal} uidOriginal={uidOriginal} anexosOriginais={modo === 'encaminhar' ? (original.data?.anexos ?? []) : []} inicial={inicial} />
    </Tela>
  );
}

function Formulario({
  modo,
  pastaOriginal,
  uidOriginal,
  anexosOriginais,
  inicial,
}: {
  modo: ModoEscrever;
  pastaOriginal: string;
  uidOriginal: number;
  anexosOriginais: { secao: string; nome: string; tamanho: number }[];
  inicial: Inicial;
}) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const estado = useEstadoEmail();
  const enviar = useEnviar();
  const salvar = useRascunho();
  useVigiarReconexao(enviar.error ?? salvar.error);

  const [para, setPara] = useState(inicial.para);
  const [cc, setCc] = useState(inicial.cc);
  const [cco, setCco] = useState('');
  const [verCopias, setVerCopias] = useState(!!inicial.cc);
  const [assunto, setAssunto] = useState(inicial.assunto);
  const [texto, setTexto] = useState(inicial.texto);
  const [assinatura, setAssinatura] = useState(inicial.assinatura);
  const [anexos, setAnexos] = useState<ArquivoEmail[]>([]);
  const [encaminhados, setEncaminhados] = useState<Set<string>>(() => new Set(inicial.encaminhados));
  const [rascunhoId, setRascunhoId] = useState<string | null>(inicial.rascunhoId);
  const [focado, setFocado] = useState<CampoEndereco | null>(null);

  const valorDo = { para, cc, cco }[focado ?? 'para'];
  const termo = focado ? (valorDo.split(/[,;]/).pop() ?? '').trim() : '';
  const contatos = useContatos(termo);

  function escolherContato(emailContato: string) {
    if (!focado) return;
    const partes = valorDo.split(/[,;]/);
    partes[partes.length - 1] = ` ${emailContato}`;
    const novo = `${partes.join(',').replace(/^\s+/, '')}, `;
    ({ para: setPara, cc: setCc, cco: setCco })[focado](novo);
  }

  const somaAnexos = anexos.reduce((s, a) => s + (a.tamanho ?? 0), 0);

  function juntar(novos: ArquivoEmail[]) {
    const soma = somaAnexos + novos.reduce((s, a) => s + (a.tamanho ?? 0), 0);
    if (soma > LIMITE_ENVIO) {
      Alert.alert('Anexos grandes demais', 'Os anexos de um e-mail podem somar até 7 MB.');
      return;
    }
    setAnexos((atual) => [...atual, ...novos]);
  }

  async function adicionarFoto(camera: boolean) {
    const permissao = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permissao.granted) {
      Alert.alert('Sem permissão', camera ? 'Libere a câmera nas configurações para fotografar.' : 'Libere as fotos nas configurações para anexar.');
      return;
    }
    const opcoes: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.7, allowsMultipleSelection: !camera };
    const r = camera ? await ImagePicker.launchCameraAsync(opcoes) : await ImagePicker.launchImageLibraryAsync(opcoes);
    if (r.canceled) return;
    juntar(r.assets.map((a, i) => ({ uri: a.uri, nome: a.fileName ?? `foto-${Date.now()}-${i}.jpg`, tipo: a.mimeType ?? 'image/jpeg', tamanho: a.fileSize })));
  }

  async function adicionarArquivo() {
    const r = await DocumentPicker.getDocumentAsync({ multiple: true, copyToCacheDirectory: true });
    if (r.canceled) return;
    juntar(r.assets.map((a) => ({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/octet-stream', tamanho: a.size })));
  }

  function dados(): DadosEnvio {
    return {
      modo,
      para,
      cc,
      cco,
      assunto,
      texto,
      assinatura,
      pasta: uidOriginal ? pastaOriginal : undefined,
      uid: uidOriginal || undefined,
      encaminhar_anexo: modo === 'encaminhar' ? Array.from(encaminhados) : undefined,
      rascunho_uid: rascunhoId,
      anexos,
    };
  }

  function mandar() {
    if (!para.trim() && !cc.trim() && !cco.trim()) {
      Alert.alert('Para quem?', 'Informe pelo menos um destinatário.');
      return;
    }
    const ir = () =>
      enviar.mutate(dados(), {
        onSuccess: (r) => {
          const avisos = [r.recusados.length ? `Não chegou para: ${r.recusados.join(', ')}` : '', r.aviso].filter(Boolean);
          if (avisos.length) Alert.alert('Enviado', avisos.join('\n\n'));
          if (router.canGoBack()) router.back();
        },
        onError: (e) => Alert.alert('Não deu para enviar', mensagemDoErro(e)),
      });
    if (!assunto.trim()) {
      Alert.alert('Sem assunto', 'Enviar mesmo assim?', [
        { text: 'Voltar', style: 'cancel' },
        { text: 'Enviar', onPress: ir },
      ]);
      return;
    }
    ir();
  }

  function guardarRascunho() {
    salvar.mutate(dados(), {
      onSuccess: (r) => {
        if (r.uid) setRascunhoId(String(r.uid));
        Alert.alert('Rascunho salvo', 'Ele fica na pasta Rascunhos.');
      },
      onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)),
    });
  }

  const conta = estado.data?.conta;
  const temPropria = !!conta?.assinatura;

  return (
        <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
          <ScrollView contentContainerStyle={{ padding: 20, gap: 14, paddingBottom: 40 }} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
            {conta ? (
              <Texto variante="legenda" tom="fraco">
                De: {conta.nome_exibicao ? `${conta.nome_exibicao} <${conta.email}>` : conta.email}
              </Texto>
            ) : null}
            <Campo
              rotulo="Para"
              placeholder="nome@empresa.com.br, outro@…"
              value={para}
              onChangeText={setPara}
              onFocus={() => setFocado('para')}
              autoCapitalize="none"
              autoCorrect={false}
              keyboardType="email-address"
            />
            {focado === 'para' ? <Sugestoes contatos={contatos.data ?? []} aoEscolher={escolherContato} /> : null}
            {verCopias ? (
              <>
                <Campo rotulo="Cc" value={cc} onChangeText={setCc} onFocus={() => setFocado('cc')} autoCapitalize="none" autoCorrect={false} keyboardType="email-address" />
                {focado === 'cc' ? <Sugestoes contatos={contatos.data ?? []} aoEscolher={escolherContato} /> : null}
                <Campo rotulo="Cco (cópia oculta)" value={cco} onChangeText={setCco} onFocus={() => setFocado('cco')} autoCapitalize="none" autoCorrect={false} keyboardType="email-address" />
                {focado === 'cco' ? <Sugestoes contatos={contatos.data ?? []} aoEscolher={escolherContato} /> : null}
              </>
            ) : (
              <Pressionavel onPress={() => setVerCopias(true)} style={{ alignSelf: 'flex-start', paddingVertical: 2 }}>
                <Texto variante="legenda" tom="marca">
                  + Cc / Cco
                </Texto>
              </Pressionavel>
            )}
            <Campo rotulo="Assunto" value={assunto} onChangeText={setAssunto} onFocus={() => setFocado(null)} maxLength={250} />
            <Campo rotulo="Mensagem" placeholder="Escreva aqui…" value={texto} onChangeText={setTexto} onFocus={() => setFocado(null)} multiline textAlignVertical="top" style={{ minHeight: 180 }} />

            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, padding: 14, borderRadius: raios.md, backgroundColor: cores.superficie, borderWidth: 1, borderColor: cores.borda }}>
              <Icone nome="ribbon-outline" tamanho={20} cor={marca[500]} />
              <View style={{ flex: 1 }}>
                <Texto variante="corpoForte">Assinatura</Texto>
                <Texto variante="legenda" tom="fraco">
                  {temPropria ? 'A sua assinatura (Configurações do e-mail)' : 'Padrão da Rede Confiança, com a logo'}
                </Texto>
              </View>
              <Switch value={assinatura} onValueChange={setAssinatura} trackColor={{ true: marca[500] }} />
            </View>
            {uidOriginal && modo !== 'encaminhar' ? (
              <Texto variante="legenda" tom="fraco">
                A mensagem original vai citada embaixo, como no portal.
              </Texto>
            ) : null}

            {modo === 'encaminhar' && anexosOriginais.length ? (
              <View style={{ gap: 8 }}>
                <Texto variante="legenda" tom="suave">
                  Anexos da mensagem encaminhada
                </Texto>
                {anexosOriginais.map((a) => {
                  const vai = encaminhados.has(a.nome);
                  return (
                    <Pressionavel
                      key={a.secao}
                      onPress={() =>
                        setEncaminhados((atual) => {
                          const novo = new Set(atual);
                          if (novo.has(a.nome)) novo.delete(a.nome);
                          else novo.add(a.nome);
                          return novo;
                        })
                      }
                      style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 12, borderRadius: raios.md, backgroundColor: cores.superficie, borderWidth: 1, borderColor: vai ? marca[500] : cores.borda }}>
                      <Icone nome={vai ? 'checkbox' : 'square-outline'} tamanho={20} cor={vai ? marca[500] : cores.texto3} />
                      <Texto variante="legenda" className="flex-1" numberOfLines={1}>
                        {a.nome}
                      </Texto>
                      <Texto variante="legenda" tom="fraco">
                        {tamanhoArquivo(a.tamanho)}
                      </Texto>
                    </Pressionavel>
                  );
                })}
              </View>
            ) : null}

            <View style={{ gap: 8 }}>
              <Texto variante="legenda" tom="suave">
                Anexos {anexos.length ? `(${tamanhoArquivo(somaAnexos)} de 7 MB)` : ''}
              </Texto>
              {anexos.map((a, i) => (
                <View key={`${a.uri}-${i}`} style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 12, borderRadius: raios.md, backgroundColor: cores.superficie }}>
                  <Icone nome={a.tipo.startsWith('image/') ? 'image-outline' : 'document-outline'} tamanho={20} cor={marca[500]} />
                  <Texto variante="legenda" className="flex-1" numberOfLines={1}>
                    {a.nome}
                  </Texto>
                  <Pressionavel onPress={() => setAnexos((atual) => atual.filter((_, j) => j !== i))} hitSlop={10} accessibilityLabel={`Remover ${a.nome}`}>
                    <Icone nome="close-circle" tamanho={20} cor={cores.texto3} />
                  </Pressionavel>
                </View>
              ))}
              <View style={{ flexDirection: 'row', gap: 8 }}>
                {Platform.OS !== 'web' ? <BotaoAnexo icone="camera-outline" rotulo="Câmera" onPress={() => void adicionarFoto(true)} /> : null}
                <BotaoAnexo icone="images-outline" rotulo="Fotos" onPress={() => void adicionarFoto(false)} />
                <BotaoAnexo icone="document-attach-outline" rotulo="Arquivo" onPress={() => void adicionarArquivo()} />
              </View>
            </View>

            {enviar.isError ? (
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, padding: 12, borderRadius: raios.md, backgroundColor: comAlfa(corEstado.perigo, 0.1) }}>
                <Icone nome="alert-circle" tamanho={18} cor={corEstado.perigo} />
                <Texto variante="legenda" tom="perigo" className="flex-1">
                  {mensagemDoErro(enviar.error)}
                </Texto>
              </View>
            ) : null}
          </ScrollView>
          <View style={{ flexDirection: 'row', gap: 10, paddingHorizontal: 20, paddingTop: 12, paddingBottom: Math.max(insets.bottom, 16), borderTopWidth: 1, borderTopColor: cores.borda, backgroundColor: cores.superficie }}>
            <View style={{ flex: 1 }}>
              <Botao titulo="Rascunho" variante="secundario" icone="save-outline" carregando={salvar.isPending} desativado={enviar.isPending} onPress={guardarRascunho} />
            </View>
            <View style={{ flex: 2 }}>
              <Botao titulo={enviar.isPending ? 'Enviando…' : 'Enviar'} icone="paper-plane" carregando={enviar.isPending} desativado={salvar.isPending} onPress={mandar} />
            </View>
          </View>
        </KeyboardAvoidingView>
  );
}

function Sugestoes({ contatos, aoEscolher }: { contatos: { nome: string; email: string; setor: string }[]; aoEscolher: (email: string) => void }) {
  const cores = useCores();
  if (!contatos.length) return null;
  return (
    <View style={{ marginTop: -6, borderRadius: raios.md, borderWidth: 1, borderColor: cores.borda, backgroundColor: cores.superficie, overflow: 'hidden' }}>
      {contatos.map((c) => (
        <Pressionavel key={c.email} onPress={() => aoEscolher(c.email)} escala={0.99} style={{ paddingVertical: 10, paddingHorizontal: 14, borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
          <Texto variante="legenda" numberOfLines={1}>
            {c.nome || c.email}
          </Texto>
          <Texto variante="legenda" tom="fraco" numberOfLines={1} style={{ fontSize: 11 }}>
            {c.email}
            {c.setor ? ` · ${c.setor}` : ''}
          </Texto>
        </Pressionavel>
      ))}
    </View>
  );
}

function BotaoAnexo({ icone, rotulo, onPress }: { icone: NomeIcone; rotulo: string; onPress: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={onPress}
      vibrar
      escala={0.95}
      style={{ flex: 1, height: 64, borderRadius: raios.md, borderWidth: 1.5, borderStyle: 'dashed', borderColor: cores.borda, alignItems: 'center', justifyContent: 'center', gap: 4, backgroundColor: cores.superficie }}>
      <Icone nome={icone} tamanho={20} cor={marca[500]} />
      <Texto variante="legenda" tom="suave">
        {rotulo}
      </Texto>
    </Pressionavel>
  );
}
