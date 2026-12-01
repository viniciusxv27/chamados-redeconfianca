/**
 * Arquivo aberto DENTRO do app (contracheque, documento, comprovante, anexo…).
 *
 * O link assinado da API (api_mobile/arquivos.py, vale 5 min) é lido por uma pagininha local na
 * WebView, com a origem do portal (baseUrl), então o pedido é do mesmo endereço do arquivo:
 * - PDF: desenhado página a página com o PDF.js (o mesmo que o portal usa nos comunicados) —
 *   a WebView do Android não mostra PDF sozinha;
 * - imagem: na tela, com pinça para ampliar;
 * - outro tipo: a própria WebView abre.
 * "Compartilhar" baixa para o cache do app e abre a folha do sistema (salvar em Arquivos, WhatsApp…).
 */
import { File, Paths } from 'expo-file-system';
import { router, useLocalSearchParams } from 'expo-router';
import * as Sharing from 'expo-sharing';
import { useState } from 'react';
import { ActivityIndicator, Alert, Platform, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Web } from '@/components/ui/web';

import { BotaoIcone, Tela, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useTema } from '@/providers/tema';
import { URL_PORTAL } from '@/services/api';

const PDFJS = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js';
const WORKER = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';

function pagina(url: string, escuro: boolean) {
  const fundo = escuro ? '#0A0A0A' : '#F3F4F6';
  const texto = escuro ? '#E5E7EB' : '#374151';
  return `<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=5, user-scalable=yes">
<style>
  html,body{margin:0;background:${fundo};color:${texto};font-family:-apple-system,Roboto,sans-serif}
  #paginas{display:flex;flex-direction:column;gap:10px;padding:10px;align-items:center}
  canvas,img{max-width:100%;height:auto;background:#fff;border-radius:6px;box-shadow:0 2px 10px rgba(0,0,0,.18)}
  #aviso{padding:40px 20px;text-align:center;font-size:15px}
</style></head><body>
<div id="aviso">Abrindo o arquivo…</div><div id="paginas"></div>
<script>
var URL_ARQUIVO = ${JSON.stringify(url)};
function avisar(t){ document.getElementById('aviso').textContent = t; }
function falhou(){ avisar('Não foi possível abrir este arquivo. Use "Compartilhar" para abrir em outro app.'); }
function carregarPdfJs(){ return new Promise(function(ok, erro){ var s=document.createElement('script'); s.src=${JSON.stringify(PDFJS)};
  s.onload=function(){ pdfjsLib.GlobalWorkerOptions.workerSrc=${JSON.stringify(WORKER)}; ok(pdfjsLib); }; s.onerror=erro; document.head.appendChild(s); }); }
fetch(URL_ARQUIVO, {credentials:'same-origin'}).then(function(r){
  if(!r.ok) throw new Error('http '+r.status);
  var tipo=(r.headers.get('content-type')||'').toLowerCase();
  if(tipo.indexOf('pdf')>=0) return r.arrayBuffer().then(function(dados){
    return carregarPdfJs().then(function(lib){ return lib.getDocument({data:dados}).promise; }).then(function(pdf){
      avisar(''); document.getElementById('aviso').style.display='none';
      var largura=Math.min(window.innerWidth-20, 1200), cadeia=Promise.resolve();
      for(var n=1;n<=pdf.numPages;n++){ (function(n){ cadeia=cadeia.then(function(){ return pdf.getPage(n).then(function(p){
        var base=p.getViewport({scale:1}), escala=(largura/base.width)*(window.devicePixelRatio||2), vp=p.getViewport({scale:escala});
        var c=document.createElement('canvas'); c.width=vp.width; c.height=vp.height; c.style.width=largura+'px';
        document.getElementById('paginas').appendChild(c);
        return p.render({canvasContext:c.getContext('2d'), viewport:vp}).promise; }); }); })(n); }
      return cadeia; }); });
  if(tipo.indexOf('image/')===0) return r.blob().then(function(b){ var i=document.createElement('img'); i.src=URL.createObjectURL(b);
    document.getElementById('aviso').style.display='none'; document.getElementById('paginas').appendChild(i); });
  window.location.href = URL_ARQUIVO;
}).catch(falhou);
</script></body></html>`;
}

export default function ArquivoNoApp() {
  const { url: urlBruta = '', nome = 'arquivo', titulo } = useLocalSearchParams<{ url?: string; nome?: string; titulo?: string }>();
  // Link http do servidor (atrás do proxy HTTPS) seria bloqueado no Android: vira https.
  const url = URL_PORTAL.startsWith('https://') && /^http:\/\//i.test(String(urlBruta)) ? `https://${String(urlBruta).slice(7)}` : String(urlBruta);
  const { escuro, cores } = useTema();
  const insets = useSafeAreaInsets();
  const [compartilhando, setCompartilhando] = useState(false);

  async function compartilhar() {
    if (compartilhando) return;
    setCompartilhando(true);
    try {
      const limpo = String(nome).replace(/[^\w.\- ]+/g, '_') || 'arquivo';
      const destino = new File(Paths.cache, limpo);
      if (destino.exists) destino.delete();
      const local = await File.downloadFileAsync(String(url), destino);
      if (!(await Sharing.isAvailableAsync())) throw new Error('sem compartilhamento');
      await Sharing.shareAsync(local.uri, { mimeType: local.type || undefined, dialogTitle: 'Compartilhar arquivo' });
    } catch {
      Alert.alert('Não deu para compartilhar', 'O link do arquivo vale poucos minutos. Volte e abra de novo.');
    } finally {
      setCompartilhando(false);
    }
  }

  return (
    <Tela>
      <View className="flex-row items-center gap-2 px-3 pb-2" style={{ paddingTop: insets.top + 6 }}>
        <BotaoIcone icone="chevron-back" rotulo="Voltar" onPress={() => (router.canGoBack() ? router.back() : router.replace('/'))} />
        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
          {titulo || nome}
        </Texto>
        {Platform.OS !== 'web' ? (
          compartilhando ? (
            <View style={{ width: 40, alignItems: 'center' }}>
              <ActivityIndicator color={marca[500]} />
            </View>
          ) : (
            <BotaoIcone icone="share-outline" rotulo="Compartilhar" onPress={() => void compartilhar()} />
          )
        ) : null}
      </View>
      {url ? (
        <Web
          source={{ html: pagina(String(url), escuro), baseUrl: URL_PORTAL }}
          originWhitelist={['*']}
          style={{ flex: 1, backgroundColor: cores.fundo }}
          javaScriptEnabled
          domStorageEnabled
          setSupportMultipleWindows={false}
          startInLoadingState
          renderLoading={() => (
            <View style={{ position: 'absolute', inset: 0, alignItems: 'center', justifyContent: 'center', backgroundColor: cores.fundo }}>
              <ActivityIndicator color={marca[500]} />
            </View>
          )}
        />
      ) : (
        <Texto tom="fraco" style={{ padding: 24 }}>
          Arquivo não informado.
        </Texto>
      )}
    </Tela>
  );
}
