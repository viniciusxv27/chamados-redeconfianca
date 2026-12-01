/**
 * Página do portal por dentro do app (WebView), no lugar de abrir o navegador.
 *
 * - Caminho do portal ("/power-bi/3/"): com a pessoa logada no app, pede à API um link de
 *   entrada de uso único (api_mobile/portal_sessao.py) — a página abre já logada no portal,
 *   com as mesmas permissões e bloqueios da web. Sem login no app (tela de entrar), abre direto.
 * - Endereço de fora (painel do Power BI, link de um comunicado): abre direto aqui dentro.
 * - O portal reconhece o app (window.__rcWebview, templates/_webview_compat.html): alert/confirm
 *   viram popup da página e janela nova abre na mesma tela.
 * - Voltar (botão do Android e o da barra) volta dentro da página antes de fechar a tela.
 */
import { useLocalSearchParams, router } from 'expo-router';
import * as ScreenOrientation from 'expo-screen-orientation';
import { useQuery } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, BackHandler, Linking, Platform, View } from 'react-native';
import type { WebViewNavigation } from 'react-native-webview';
import { type ControleWeb, Web } from '@/components/ui/web';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { BotaoIcone, EstadoErro, Tela, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { useSessao } from '@/providers/sessao';
import { api, mensagemDoErro, URL_PORTAL } from '@/services/api';

const MARCA_DO_APP = 'window.__rcWebview = true; true;';

/** Força https quando o portal é https (link http vindo do servidor seria bloqueado no Android). */
function seguro(url: string) {
  return URL_PORTAL.startsWith('https://') && /^http:\/\//i.test(url) ? `https://${url.slice('http://'.length)}` : url;
}

function enderecoCompleto(caminho: string) {
  if (/^https?:\/\//.test(caminho)) return seguro(caminho);
  return /^https?:\/\//.test(caminho) ? caminho : `${URL_PORTAL}${caminho.startsWith('/') ? '' : '/'}${caminho}`;
}

/** Caminho interno do portal ("/x") a partir do que veio (caminho ou URL do próprio portal). */
function caminhoDoPortal(valor: string): string | null {
  if (valor.startsWith('/') && !valor.startsWith('//')) return valor;
  try {
    const url = new URL(valor);
    if (url.origin === new URL(URL_PORTAL).origin) return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    // endereço estranho: abre como veio
  }
  return null;
}

export default function PaginaDoPortal() {
  const { caminho = '/', titulo, paisagem } = useLocalSearchParams<{ caminho?: string; titulo?: string; paisagem?: string }>();
  const { estado } = useSessao();
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const web = useRef<ControleWeb>(null);
  const [tentativa, setTentativa] = useState(0);
  const [progresso, setProgresso] = useState(0);
  const [podeVoltar, setPodeVoltar] = useState(false);
  const [tituloDaPagina, setTituloDaPagina] = useState('');

  // Monta o endereço: caminho do portal + app logado = link de entrada de uso único (não fica em cache).
  const interno = caminhoDoPortal(String(caminho));
  const pelaPonte = !!interno && estado === 'logado';
  const ponte = useQuery({
    queryKey: ['portal-sessao', interno, tentativa],
    queryFn: () => api.post<{ url: string }>('/portal/sessao/', { caminho: interno }).then((r) => seguro(r.data.url)),
    enabled: pelaPonte,
    gcTime: 0,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: 1,
  });
  const fonte = pelaPonte ? (ponte.data ?? null) : enderecoCompleto(String(caminho));
  const erro = pelaPonte ? ponte.error : null;

  // Painel (Power BI): deixa virar o celular de lado enquanto a tela está aberta; ao sair, volta em pé.
  useEffect(() => {
    if (paisagem !== '1') return;
    void ScreenOrientation.unlockAsync().catch(() => undefined);
    return () => {
      void ScreenOrientation.lockAsync(ScreenOrientation.OrientationLock.PORTRAIT_UP).catch(() => undefined);
    };
  }, [paisagem]);

  const voltar = useCallback(() => {
    if (podeVoltar) {
      web.current?.goBack();
      return true;
    }
    if (router.canGoBack()) router.back();
    else router.replace('/');
    return true;
  }, [podeVoltar]);

  useEffect(() => {
    if (Platform.OS !== 'android') return;
    const sub = BackHandler.addEventListener('hardwareBackPress', voltar);
    return () => sub.remove();
  }, [voltar]);

  const aoNavegar = (nav: WebViewNavigation) => {
    setPodeVoltar(nav.canGoBack);
    if (nav.title && !/^https?:/.test(nav.title)) setTituloDaPagina(nav.title.replace(/\s*[|–-]\s*Rede Confian[çc]a.*$/i, ''));
  };

  const fechar = () => (router.canGoBack() ? router.back() : router.replace('/'));
  const nomeNaBarra = titulo || tituloDaPagina || 'Portal';

  return (
    <Tela>
      <View className="flex-row items-center gap-2 px-3 pb-2" style={{ paddingTop: insets.top + 6 }}>
        <BotaoIcone icone="chevron-back" rotulo="Voltar" onPress={voltar} />
        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
          {nomeNaBarra}
        </Texto>
        <BotaoIcone icone="refresh" rotulo="Recarregar" onPress={() => (fonte ? web.current?.reload() : setTentativa((n) => n + 1))} />
        {podeVoltar ? <BotaoIcone icone="close" rotulo="Fechar" onPress={fechar} /> : null}
      </View>
      <View style={{ height: 2, backgroundColor: 'transparent' }}>
        {progresso > 0 && progresso < 1 ? <View style={{ height: 2, width: `${Math.round(progresso * 100)}%`, backgroundColor: marca[500] }} /> : null}
      </View>

      {erro ? (
        <EstadoErro mensagem={mensagemDoErro(erro)} aoTentar={() => setTentativa((n) => n + 1)} />
      ) : !fonte ? (
        <View className="flex-1 items-center justify-center">
          <ActivityIndicator color={marca[500]} />
        </View>
      ) : (
        <Web
          ref={web}
          source={{ uri: fonte }}
          style={{ flex: 1, backgroundColor: cores.fundo }}
          injectedJavaScriptBeforeContentLoaded={MARCA_DO_APP}
          domStorageEnabled
          javaScriptEnabled
          sharedCookiesEnabled
          thirdPartyCookiesEnabled
          allowsInlineMediaPlayback
          mediaPlaybackRequiresUserAction={false}
          allowsBackForwardNavigationGestures
          pullToRefreshEnabled
          setSupportMultipleWindows={false}
          allowsFullscreenVideo
          startInLoadingState
          renderLoading={() => (
            <View style={{ position: 'absolute', inset: 0, alignItems: 'center', justifyContent: 'center', backgroundColor: cores.fundo }}>
              <ActivityIndicator color={marca[500]} />
            </View>
          )}
          onLoadProgress={(e) => setProgresso(e.nativeEvent.progress)}
          onNavigationStateChange={aoNavegar}
          onShouldStartLoadWithRequest={(req) => {
            // Telefone, e-mail, WhatsApp e lojas de apps: o sistema abre (a WebView não sabe).
            if (/^(tel|mailto|whatsapp|intent|market|sms):/i.test(req.url)) {
              void Linking.openURL(req.url).catch(() => undefined);
              return false;
            }
            // Link http:// (o servidor atrás do proxy HTTPS às vezes monta assim): o Android bloqueia
            // texto claro (net::ERR_CLEARTEXT_NOT_PERMITTED). Troca por https e segue.
            if (/^http:\/\//i.test(req.url) && URL_PORTAL.startsWith('https://')) {
              const https = `https://${req.url.slice('http://'.length)}`;
              web.current?.injectJavaScript(`window.location.replace(${JSON.stringify(https)}); true;`);
              return false;
            }
            return true;
          }}
          renderError={(_d, _c, descricao) => (
            <View style={{ position: 'absolute', inset: 0, backgroundColor: cores.fundo }}>
              <EstadoErro mensagem={descricao || 'Não foi possível abrir a página.'} aoTentar={() => setTentativa((n) => n + 1)} />
            </View>
          )}
        />
      )}
    </Tela>
  );
}
