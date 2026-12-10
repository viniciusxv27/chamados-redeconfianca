import { router } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, Switch, View } from 'react-native';

import { COR_EMAIL } from '@/components/modulos/email/pecas';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, Cartao, EsqueletoDetalhe, EstadoErro, Icone, Segmentado, Tela, Texto } from '@/components/ui';
import { Web } from '@/components/ui/web';
import { marca } from '@/constants/theme';
import { useCriarPasta, useDesconectar, useEstadoEmail, usePreferencias } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import { mensagemDoErro, URL_PORTAL } from '@/services/api';
import { type ContaEmail, email } from '@/services/modulos/email';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

type Jeito = 'modelo' | 'texto';

function escapar(t: string) {
  return t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

/** Assinatura (HTML) → texto, para editar a própria no campo. */
function htmlParaTexto(html: string) {
  return html
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/p>\s*<p[^>]*>/gi, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&')
    .trim();
}

/** Preferências do e-mail (a janela de configurações da web): aviso de e-mail novo, nome, assinatura, pasta nova e desconectar. */
export default function PreferenciasEmail() {
  const estado = useEstadoEmail();
  const conta = estado.data?.conta;

  if (estado.isPending) {
    return (
      <Tela>
        <BarraDetalhe />
        <View className="px-5">
          <EsqueletoDetalhe />
        </View>
      </Tela>
    );
  }
  if (!conta || !estado.data?.conectado) {
    return (
      <Tela>
        <BarraDetalhe />
        <EstadoErro mensagem={estado.error ? mensagemDoErro(estado.error) : 'Conecte seu e-mail primeiro.'} aoTentar={() => (estado.error ? void estado.refetch() : router.back())} />
      </Tela>
    );
  }

  return <Formulario conta={conta} />;
}

function Formulario({ conta }: { conta: ContaEmail }) {
  const cores = useCores();
  const salvar = usePreferencias();
  const desconectar = useDesconectar();
  const criarPasta = useCriarPasta();
  const propria = !!conta.assinatura && !conta.assinatura.includes('assinatura-rc');
  const [nome, setNome] = useState(conta.nome_exibicao);
  const [jeito, setJeito] = useState<Jeito>(propria ? 'texto' : 'modelo');
  const [modeloNome, setModeloNome] = useState(conta.nome);
  const [modeloCargo, setModeloCargo] = useState(conta.cargo);
  const [modeloTel, setModeloTel] = useState('');
  const [textoProprio, setTextoProprio] = useState(propria ? htmlParaTexto(conta.assinatura) : '');
  const [gerando, setGerando] = useState(false);
  const [novaPasta, setNovaPasta] = useState('');

  const assinaturaAtual = conta.assinatura || conta.assinatura_padrao;
  const aviso = (titulo: string) => ({ onSuccess: () => Alert.alert(titulo), onError: (e: unknown) => Alert.alert('Não deu para salvar', mensagemDoErro(e)) });

  async function salvarAssinatura() {
    if (jeito === 'texto') {
      const html = textoProprio.trim() ? `<p>${escapar(textoProprio.trim()).replace(/\n/g, '<br>')}</p>` : '';
      salvar.mutate({ assinatura: html }, aviso('Assinatura salva'));
      return;
    }
    setGerando(true);
    try {
      const html = await email.assinaturaModelo(modeloNome, modeloCargo, modeloTel);
      salvar.mutate({ assinatura: html }, aviso('Assinatura salva'));
    } catch (e) {
      Alert.alert('Não deu para montar a assinatura', mensagemDoErro(e));
    } finally {
      setGerando(false);
    }
  }

  return (
    <Tela>
      <BarraDetalhe />
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <ScrollView contentContainerStyle={{ paddingBottom: 56 }} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
          <CabecalhoGrande titulo="Configurações" subtitulo={conta.email} />
          <View style={{ paddingHorizontal: 20, gap: 20 }}>
            <Cartao style={{ padding: 16, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: comAlfa(COR_EMAIL, 0.15), alignItems: 'center', justifyContent: 'center' }}>
                <Icone nome="notifications-outline" tamanho={20} cor={COR_EMAIL} />
              </View>
              <View style={{ flex: 1 }}>
                <Texto variante="corpoForte">Avisar e-mail novo</Texto>
                <Texto variante="legenda" tom="fraco">
                  Notificação no celular (e no computador) quando chega mensagem na caixa de entrada.
                </Texto>
              </View>
              <Switch
                value={conta.avisar_novos}
                onValueChange={(v) => salvar.mutate({ avisar_novos: v }, { onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)) })}
                trackColor={{ true: marca[500] }}
              />
            </Cartao>

            <View style={{ gap: 10 }}>
              <Campo rotulo="Nome que aparece para quem recebe" value={nome} onChangeText={setNome} maxLength={150} placeholder={conta.nome} />
              <Botao titulo="Salvar nome" variante="secundario" icone="checkmark" carregando={salvar.isPending} desativado={nome === conta.nome_exibicao} onPress={() => salvar.mutate({ nome_exibicao: nome.trim() }, aviso('Nome salvo'))} />
            </View>

            <View style={{ gap: 12 }}>
              <Texto variante="titulo3">Assinatura</Texto>
              <Texto variante="legenda" tom="fraco">
                {conta.assinatura ? 'Esta é a sua assinatura:' : 'Sem assinatura própria, vai a padrão da Rede Confiança:'}
              </Texto>
              <View style={{ height: 170, borderWidth: 1, borderColor: cores.borda, backgroundColor: '#FFFFFF' }}>
                <Web
                  source={{ html: `<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head><body style="margin:8px;font-family:Arial,sans-serif;font-size:14px">${assinaturaAtual}</body></html>`, baseUrl: URL_PORTAL }}
                  originWhitelist={['*']}
                  javaScriptEnabled={false}
                  onShouldStartLoadWithRequest={(r) => /^(about:|data:)/i.test(r.url) || r.url.replace(/\/$/, '') === URL_PORTAL}
                  style={{ flex: 1, backgroundColor: '#FFFFFF' }}
                />
              </View>
              <Segmentado<Jeito>
                opcoes={[
                  { valor: 'modelo', rotulo: 'Modelo da Rede' },
                  { valor: 'texto', rotulo: 'Escrever a minha' },
                ]}
                valor={jeito}
                aoMudar={setJeito}
              />
              {jeito === 'modelo' ? (
                <>
                  <Campo rotulo="Nome" value={modeloNome} onChangeText={setModeloNome} maxLength={80} />
                  <Campo rotulo="Cargo" value={modeloCargo} onChangeText={setModeloCargo} maxLength={80} />
                  <Campo rotulo="Telefone" value={modeloTel} onChangeText={setModeloTel} keyboardType="phone-pad" maxLength={30} placeholder="(27) 9 9999-9999" />
                </>
              ) : (
                <Campo rotulo="Sua assinatura" value={textoProprio} onChangeText={setTextoProprio} multiline textAlignVertical="top" placeholder={'Nome\nCargo\nTelefone'} />
              )}
              <Botao titulo="Salvar assinatura" icone="ribbon-outline" carregando={salvar.isPending || gerando} onPress={() => void salvarAssinatura()} />
              {conta.assinatura ? (
                <Botao titulo="Voltar para a padrão" variante="fantasma" onPress={() => salvar.mutate({ assinatura: '' }, aviso('Assinatura padrão ligada'))} />
              ) : null}
            </View>

            <View style={{ gap: 10 }}>
              <Texto variante="titulo3">Organizar</Texto>
              <Botao titulo="Pastas e subpastas" variante="secundario" icone="folder-open-outline" onPress={() => router.push('/modulo/email/pastas' as never)} />
              <Botao titulo="Regras de pasta" variante="secundario" icone="funnel-outline" onPress={() => router.push('/modulo/email/regras' as never)} />
              <Botao titulo="Seus e-mails (trocar ou adicionar)" variante="secundario" icone="people-outline" onPress={() => router.push('/modulo/email/contas' as never)} />
            </View>

            <View style={{ gap: 10 }}>
              <Texto variante="titulo3">Nova pasta</Texto>
              <Campo icone="folder-outline" placeholder="Nome da pasta" value={novaPasta} onChangeText={setNovaPasta} maxLength={80} />
              <Botao
                titulo="Criar pasta"
                variante="secundario"
                icone="add"
                carregando={criarPasta.isPending}
                desativado={!novaPasta.trim()}
                onPress={() =>
                  criarPasta.mutate(novaPasta.trim(), {
                    onSuccess: () => {
                      setNovaPasta('');
                      Alert.alert('Pasta criada');
                    },
                    onError: (e) => Alert.alert('Não deu para criar', mensagemDoErro(e)),
                  })
                }
              />
            </View>

            <Botao titulo="Abrir o e-mail no portal" variante="fantasma" icone="globe-outline" onPress={() => void abrirNoPortal('/email/', 'E-mail')} />
            <Botao
              titulo="Desconectar e-mail"
              variante="perigo"
              icone="log-out-outline"
              carregando={desconectar.isPending}
              onPress={() =>
                Alert.alert(`Desconectar ${conta.email}?`, 'A senha deste e-mail é apagada do portal (no app e na web); se houver outro e-mail ligado, a caixa passa para ele. Para ler de novo, é só conectar com a senha.', [
                  { text: 'Cancelar', style: 'cancel' },
                  {
                    text: 'Desconectar',
                    style: 'destructive',
                    onPress: () =>
                      desconectar.mutate(undefined, {
                        onSuccess: () => router.dismissTo('/modulo/email' as never),
                        onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
                      }),
                  },
                ])
              }
            />
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </Tela>
  );
}
