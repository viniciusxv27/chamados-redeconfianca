/**
 * Abertura do app — versão simples e à prova de layout.
 *
 * Por que assim: as versões anteriores (Reanimated) ficavam coladas no topo em alguns Android
 * (Galaxy Fold): o contêiner animado perdia o flex:1 e a coluna "centralizada" tinha altura do
 * conteúdo. Aqui:
 *  - janela própria em tela cheia (Modal) — o tamanho vem do aparelho;
 *  - layout só com View comum e StyleSheet (flex:1 + alignItems/justifyContent center);
 *  - animação com o Animated do próprio React Native (driver nativo), só opacidade e escala,
 *    aplicada em peças de tamanho fixo — nada de layout dentro de estilo animado.
 *
 * Movimento: o símbolo aparece crescendo de leve e fica "respirando" (pulso suave), um anel
 * laranja se expande e some em loop, o nome surge por baixo; ao terminar, tudo esmaece.
 */
import * as SplashScreen from 'expo-splash-screen';
import { useEffect, useState } from 'react';
import { AccessibilityInfo, Animated, Easing, Image, Modal, StyleSheet, Text, View } from 'react-native';

import { estado, fontes, marca } from '@/constants/theme';

const SIMBOLO = 84;
const PROPORCAO = 464 / 440; // altura / largura do logo-simbolo.png
const ANEL = 140;

export function AberturaAnimada({ pronto, aoSair, aoTerminar }: { pronto: boolean; aoSair: () => void; aoTerminar: () => void }) {
  const entrada = useState(() => new Animated.Value(0))[0];
  const pulso = useState(() => new Animated.Value(0))[0];
  const anel = useState(() => new Animated.Value(0))[0];
  const saida = useState(() => new Animated.Value(1))[0];
  const [tempoMinimo, setTempoMinimo] = useState(false);
  const [reduzido, setReduzido] = useState(false);

  useEffect(() => {
    void SplashScreen.hideAsync();
    let vivo = true;
    void AccessibilityInfo.isReduceMotionEnabled().then((r) => vivo && setReduzido(r));
    Animated.timing(entrada, { toValue: 1, duration: 700, easing: Easing.out(Easing.back(1.4)), useNativeDriver: true }).start();
    const loopPulso = Animated.loop(
      Animated.sequence([
        Animated.timing(pulso, { toValue: 1, duration: 900, easing: Easing.inOut(Easing.sin), useNativeDriver: true }),
        Animated.timing(pulso, { toValue: 0, duration: 900, easing: Easing.inOut(Easing.sin), useNativeDriver: true }),
      ]),
    );
    const loopAnel = Animated.loop(Animated.timing(anel, { toValue: 1, duration: 1500, easing: Easing.out(Easing.cubic), useNativeDriver: true }));
    loopPulso.start();
    loopAnel.start();
    const t = setTimeout(() => setTempoMinimo(true), 1400);
    return () => {
      vivo = false;
      clearTimeout(t);
      loopPulso.stop();
      loopAnel.stop();
    };
  }, [entrada, pulso, anel]);

  useEffect(() => {
    if (!pronto || !tempoMinimo) return;
    aoSair();
    Animated.timing(saida, { toValue: 0, duration: reduzido ? 150 : 450, easing: Easing.inOut(Easing.cubic), useNativeDriver: true }).start(() => aoTerminar());
  }, [pronto, tempoMinimo, reduzido, saida, aoSair, aoTerminar]);

  const escalaSimbolo = Animated.multiply(
    entrada.interpolate({ inputRange: [0, 1], outputRange: [0.7, 1] }),
    pulso.interpolate({ inputRange: [0, 1], outputRange: [1, 1.06] }),
  );

  return (
    <Modal visible transparent animationType="none" statusBarTranslucent navigationBarTranslucent onRequestClose={() => undefined}>
      <Animated.View style={[estilos.tela, { opacity: saida }]} accessibilityLabel="Abrindo o Rede Confiança">
        <View style={estilos.centro}>
          <View style={estilos.caixa}>
            {!reduzido ? (
              <Animated.View
                style={[
                  estilos.anel,
                  {
                    opacity: anel.interpolate({ inputRange: [0, 0.15, 1], outputRange: [0, 0.6, 0] }),
                    transform: [{ scale: anel.interpolate({ inputRange: [0, 1], outputRange: [0.6, 1.5] }) }],
                  },
                ]}
              />
            ) : null}
            <Animated.View style={{ opacity: entrada, transform: [{ scale: escalaSimbolo }] }}>
              <Image source={require('@/assets/images/logo-simbolo.png')} style={estilos.simbolo} resizeMode="contain" />
            </Animated.View>
          </View>
          <Animated.View
            style={[
              estilos.textos,
              { opacity: entrada, transform: [{ translateY: entrada.interpolate({ inputRange: [0, 1], outputRange: [12, 0] }) }] },
            ]}>
            <Text style={estilos.nome}>Rede Confiança</Text>
            <Text style={estilos.sub}>PORTAL DO COLABORADOR</Text>
          </Animated.View>
        </View>
      </Animated.View>
    </Modal>
  );
}

const estilos = StyleSheet.create({
  tela: { flex: 1, backgroundColor: estado.tinta },
  centro: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  caixa: { width: ANEL, height: ANEL, alignItems: 'center', justifyContent: 'center' },
  anel: { position: 'absolute', top: 0, left: 0, width: ANEL, height: ANEL, borderRadius: ANEL / 2, borderWidth: 2, borderColor: marca[500] },
  simbolo: { width: SIMBOLO, height: SIMBOLO * PROPORCAO },
  textos: { alignItems: 'center', marginTop: 28 },
  nome: { color: '#FFFFFF', fontFamily: fontes.extranegrito, fontSize: 24, letterSpacing: 0.3, textAlign: 'center' },
  sub: { color: 'rgba(255,255,255,0.55)', fontFamily: fontes.negrito, fontSize: 11, letterSpacing: 2.6, marginTop: 6, textAlign: 'center' },
});
