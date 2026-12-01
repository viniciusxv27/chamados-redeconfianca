/**
 * Quadro de assinatura do Renova (vendedor e cliente), como o da tela /renova/nova/ da web:
 * um <canvas> numa WebView, traço #1F0B33 com 2,4 px e o resultado em data URL PNG
 * ("data:image/png;base64,…") — o formato que o servidor confere (renova/validacao.py _assinatura).
 *
 * O quadro abre em tela cheia (Modal): assim o dedo desenha sem a rolagem do formulário roubar o gesto.
 */
import { Image } from 'expo-image';
import { useRef, useState } from 'react';
import { Modal, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Botao, Cartao, Icone, Texto } from '@/components/ui';
import { type ControleWeb, Web } from '@/components/ui/web';
import { estado, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';

const PAGINA = `<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<style>html,body{margin:0;height:100%;background:#fff;overflow:hidden;touch-action:none}
canvas{display:block;width:100%;height:100%;touch-action:none}
#linha{position:absolute;left:8%;right:8%;bottom:28%;border-bottom:1.5px dashed #C4B5FD;pointer-events:none}</style>
</head><body><div id="linha"></div><canvas id="c"></canvas><script>
var c=document.getElementById('c'),ctx=c.getContext('2d'),desenhou=false,desenhando=false,ant=null;
function preparar(){var e=window.devicePixelRatio||1,r=c.getBoundingClientRect();c.width=Math.round(r.width*e);c.height=Math.round(r.height*e);
ctx.setTransform(e,0,0,e,0,0);ctx.lineWidth=2.4;ctx.lineCap='round';ctx.lineJoin='round';ctx.strokeStyle='#1F0B33';}
preparar();
function p(ev){var r=c.getBoundingClientRect();return{x:ev.clientX-r.left,y:ev.clientY-r.top};}
c.addEventListener('pointerdown',function(ev){desenhando=true;ant=p(ev);try{c.setPointerCapture(ev.pointerId)}catch(e){};ev.preventDefault();});
c.addEventListener('pointermove',function(ev){if(!desenhando)return;var a=p(ev);ctx.beginPath();ctx.moveTo(ant.x,ant.y);ctx.lineTo(a.x,a.y);ctx.stroke();ant=a;
if(!desenhou){desenhou=true;window.ReactNativeWebView.postMessage(JSON.stringify({t:'desenhou'}));}ev.preventDefault();});
['pointerup','pointercancel'].forEach(function(t){c.addEventListener(t,function(){desenhando=false;});});
window.limpar=function(){ctx.clearRect(0,0,c.width,c.height);desenhou=false;window.ReactNativeWebView.postMessage(JSON.stringify({t:'limpo'}));};
window.pronto=function(){window.ReactNativeWebView.postMessage(JSON.stringify({t:'imagem',v:desenhou?c.toDataURL('image/png'):''}));};
</script></body></html>`;

/** Campo de assinatura: mostra a assinatura feita (ou o convite) e abre o quadro ao tocar. */
export function CampoAssinatura({ rotulo, valor, aoMudar, erro, quem }: { rotulo: string; valor: string; aoMudar: (v: string) => void; erro?: string | null; quem: string }) {
  const cores = useCores();
  const [aberto, setAberto] = useState(false);
  return (
    <View style={{ gap: 8 }}>
      <Texto variante="rotulo" tom="fraco">
        {rotulo}
      </Texto>
      <Cartao onPress={() => setAberto(true)} acessibilidade={valor ? `${rotulo}: assinada. Tocar para assinar de novo` : `Assinar: ${rotulo}`} style={{ padding: 0, overflow: 'hidden', borderWidth: erro ? 1.5 : 0, borderColor: estado.perigo }}>
        {valor ? (
          <View style={{ backgroundColor: '#FFFFFF', height: 120 }}>
            <Image source={{ uri: valor }} style={{ flex: 1 }} contentFit="contain" />
            <View style={{ position: 'absolute', right: 10, bottom: 8, flexDirection: 'row', alignItems: 'center', gap: 4 }}>
              <Icone nome="checkmark-circle" tamanho={16} cor={estado.sucesso} />
              <Texto variante="legenda" style={{ color: estado.sucesso }}>
                Assinado · tocar para refazer
              </Texto>
            </View>
          </View>
        ) : (
          <View style={{ height: 110, alignItems: 'center', justifyContent: 'center', gap: 6, backgroundColor: cores.superficie2 }}>
            <Icone nome="create-outline" tamanho={26} cor={cores.texto3} />
            <Texto variante="legenda" tom="suave">{`Toque para ${quem} assinar`}</Texto>
          </View>
        )}
      </Cartao>
      {erro ? (
        <Texto variante="legenda" tom="perigo">
          {erro}
        </Texto>
      ) : null}
      <QuadroAssinatura
        aberto={aberto}
        titulo={rotulo}
        aoFechar={() => setAberto(false)}
        aoConfirmar={(imagem) => {
          aoMudar(imagem);
          setAberto(false);
        }}
      />
    </View>
  );
}

function QuadroAssinatura({ aberto, titulo, aoFechar, aoConfirmar }: { aberto: boolean; titulo: string; aoFechar: () => void; aoConfirmar: (imagem: string) => void }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const controle = useRef<ControleWeb>(null);
  const [desenhou, setDesenhou] = useState(false);

  return (
    <Modal visible={aberto} animationType="slide" onRequestClose={aoFechar} presentationStyle="fullScreen" onShow={() => setDesenhou(false)}>
      <View style={{ flex: 1, backgroundColor: cores.fundo, paddingTop: insets.top + 12, paddingBottom: insets.bottom + 12, paddingHorizontal: 16, gap: 12 }}>
        <Texto variante="titulo3">{titulo}</Texto>
        <Texto variante="legenda" tom="suave">
          Assine com o dedo dentro do quadro branco.
        </Texto>
        <View style={{ flex: 1, maxHeight: 360, borderRadius: raios.lg, overflow: 'hidden', borderWidth: 1, borderColor: cores.borda, backgroundColor: '#FFFFFF' }}>
          {aberto ? (
            <Web
              ref={controle}
              source={{ html: PAGINA }}
              originWhitelist={['*']}
              scrollEnabled={false}
              bounces={false}
              style={{ flex: 1, backgroundColor: '#FFFFFF' }}
              onMessage={(ev) => {
                try {
                  const m = JSON.parse(ev.nativeEvent.data) as { t: string; v?: string };
                  if (m.t === 'desenhou') setDesenhou(true);
                  if (m.t === 'limpo') setDesenhou(false);
                  if (m.t === 'imagem' && m.v) aoConfirmar(m.v);
                } catch {
                  // mensagem que não é do quadro: ignora
                }
              }}
            />
          ) : null}
        </View>
        <View className="flex-row gap-3">
          <Botao titulo="Cancelar" variante="fantasma" onPress={aoFechar} style={{ flex: 1 }} />
          <Botao titulo="Limpar" variante="secundario" icone="refresh-outline" onPress={() => controle.current?.injectJavaScript('window.limpar(); true;')} style={{ flex: 1 }} />
          <Botao titulo="Pronto" icone="checkmark" desativado={!desenhou} onPress={() => controle.current?.injectJavaScript('window.pronto(); true;')} style={{ flex: 1 }} />
        </View>
      </View>
    </Modal>
  );
}
