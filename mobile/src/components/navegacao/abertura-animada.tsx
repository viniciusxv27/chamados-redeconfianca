/**
 * Abertura do app com a marca — centralizada SÓ pelo layout.
 *
 * Nada aqui usa o tamanho da janela (useWindowDimensions/Dimensions): em celular dobrável
 * (Galaxy Fold aberto) a janela pode vir com a medida da tela de fora, e a conta mandava o
 * logo para o canto. A camada cobre o pai (top/left/right/bottom 0) e uma coluna flex com
 * alignItems/justifyContent center põe tudo no meio, em qualquer tela, de pé ou deitada.
 * Os contêineres de layout são View comuns; só as peças de tamanho fixo são animadas.
 *
 *   1. um brilho laranja acende atrás e o símbolo branco entra girando de leve com mola;
 *   2. dois anéis saem do símbolo, um depois do outro, sem parar;
 *   3. "Rede Confiança" sobe e três pontinhos pulsam enquanto o app confere a sessão;
 *   4. pronto: o símbolo cresce e tudo esmaece, revelando a tela.
 * Com "reduzir movimento" ligado, só esmaece.
 */
import { Image } from 'expo-image';
import * as SplashScreen from 'expo-splash-screen';
import { useEffect, useState } from 'react';
import { View } from 'react-native';
import Animated, {
  Easing,
  Extrapolation,
  interpolate,
  type SharedValue,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withSpring,
  withTiming,
} from 'react-native-reanimated';

import { Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';

const CAIXA = 160; // área do símbolo + anéis (o brilho é maior, mas centralizado pela própria caixa)
const SIMBOLO = 78;
const PROPORCAO = 464 / 440; // altura / largura do logo-simbolo.png
const BRILHO = 210;

const COBRE_TUDO = { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 } as const;

function Ponto({ v, atraso }: { v: SharedValue<number>; atraso: number }) {
  const estilo = useAnimatedStyle(() => {
    const t = (v.get() + atraso) % 1;
    const s = interpolate(t, [0, 0.3, 0.6, 1], [0.6, 1, 0.6, 0.6], Extrapolation.CLAMP);
    return { opacity: interpolate(t, [0, 0.3, 0.6, 1], [0.35, 1, 0.35, 0.35]), transform: [{ scale: s }] };
  });
  return <Animated.View style={[{ width: 7, height: 7, borderRadius: 4, backgroundColor: marca[500] }, estilo]} />;
}

export function AberturaAnimada({ pronto, aoSair, aoTerminar }: { pronto: boolean; aoSair: () => void; aoTerminar: () => void }) {
  const reduzido = useReducedMotion();
  const entrada = useSharedValue(0);
  const anel1 = useSharedValue(0);
  const anel2 = useSharedValue(0);
  const nome = useSharedValue(0);
  const pontos = useSharedValue(0);
  const saida = useSharedValue(0);
  const [tempoMinimo, setTempoMinimo] = useState(false);

  useEffect(() => {
    if (reduzido) {
      entrada.set(1);
      nome.set(1);
    } else {
      entrada.set(withSpring(1, { damping: 12, stiffness: 110, mass: 0.9 }));
      const pulso = () => withRepeat(withSequence(withTiming(1, { duration: 1600, easing: Easing.out(Easing.cubic) }), withTiming(0, { duration: 0 })), -1, false);
      anel1.set(withDelay(300, pulso()));
      anel2.set(withDelay(1100, pulso()));
      nome.set(withDelay(350, withTiming(1, { duration: 600, easing: Easing.out(Easing.cubic) })));
      pontos.set(withDelay(600, withRepeat(withTiming(1, { duration: 1100, easing: Easing.linear }), -1, false)));
    }
    const t = setTimeout(() => setTempoMinimo(true), reduzido ? 300 : 1500);
    return () => clearTimeout(t);
  }, [reduzido, entrada, anel1, anel2, nome, pontos]);

  useEffect(() => {
    if (!pronto || !tempoMinimo) return;
    aoSair();
    saida.set(withTiming(1, { duration: reduzido ? 200 : 520, easing: Easing.inOut(Easing.cubic) }));
    const t = setTimeout(aoTerminar, reduzido ? 220 : 540);
    return () => clearTimeout(t);
  }, [pronto, tempoMinimo, reduzido, saida, aoSair, aoTerminar]);

  const camada = useAnimatedStyle(() => ({ opacity: interpolate(saida.get(), [0.2, 1], [1, 0], Extrapolation.CLAMP) }));
  const brilho = useAnimatedStyle(() => ({
    opacity: interpolate(entrada.get(), [0, 1], [0, 0.22], Extrapolation.CLAMP),
    transform: [{ scale: interpolate(entrada.get(), [0, 1], [0.4, 1]) * interpolate(saida.get(), [0, 1], [1, 1.6]) }],
  }));
  const simbolo = useAnimatedStyle(() => ({
    opacity: interpolate(entrada.get(), [0, 0.35], [0, 1], Extrapolation.CLAMP),
    transform: [
      { scale: interpolate(entrada.get(), [0, 1], [0.55, 1]) * interpolate(saida.get(), [0, 1], [1, 1.5]) },
      { rotate: `${interpolate(entrada.get(), [0, 1], [-25, 0])}deg` },
    ],
  }));
  const anelA = useAnimatedStyle(() => ({
    opacity: interpolate(anel1.get(), [0, 0.1, 1], [0, 0.7, 0], Extrapolation.CLAMP) * interpolate(saida.get(), [0, 0.3], [1, 0], Extrapolation.CLAMP),
    transform: [{ scale: interpolate(anel1.get(), [0, 1], [0.7, 1.6]) }],
  }));
  const anelB = useAnimatedStyle(() => ({
    opacity: interpolate(anel2.get(), [0, 0.1, 1], [0, 0.5, 0], Extrapolation.CLAMP) * interpolate(saida.get(), [0, 0.3], [1, 0], Extrapolation.CLAMP),
    transform: [{ scale: interpolate(anel2.get(), [0, 1], [0.7, 1.6]) }],
  }));
  const nomeEstilo = useAnimatedStyle(() => ({
    opacity: nome.get() * interpolate(saida.get(), [0, 0.5], [1, 0], Extrapolation.CLAMP),
    transform: [{ translateY: interpolate(nome.get(), [0, 1], [16, 0]) }],
  }));

  const anel = { position: 'absolute', top: 0, left: 0, width: CAIXA, height: CAIXA, borderRadius: CAIXA / 2 } as const;

  return (
    <Animated.View
      pointerEvents={pronto && tempoMinimo ? 'none' : 'auto'}
      style={[COBRE_TUDO, { zIndex: 1000, backgroundColor: estado.tinta }, camada]}
      onLayout={() => void SplashScreen.hideAsync()}
      accessibilityLabel="Abrindo o Rede Confiança">
      {/* coluna central: View comum, só flex */}
      <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center' }}>
        {/* caixa do símbolo: tamanho fixo; brilho e anéis centralizados dentro dela */}
        <View style={{ width: CAIXA, height: CAIXA, alignItems: 'center', justifyContent: 'center' }}>
          <Animated.View
            style={[
              { position: 'absolute', top: (CAIXA - BRILHO) / 2, left: (CAIXA - BRILHO) / 2, width: BRILHO, height: BRILHO, borderRadius: BRILHO / 2, backgroundColor: marca[500] },
              brilho,
            ]}
          />
          <Animated.View style={[anel, { borderWidth: 2, borderColor: marca[500] }, anelA]} />
          <Animated.View style={[anel, { borderWidth: 1.5, borderColor: marca[300] }, anelB]} />
          <Animated.View style={simbolo}>
            <Image source={require('@/assets/images/logo-simbolo.png')} style={{ width: SIMBOLO, height: SIMBOLO * PROPORCAO }} contentFit="contain" />
          </Animated.View>
        </View>

        <Animated.View style={[{ alignItems: 'center', marginTop: 44, gap: 6 }, nomeEstilo]}>
          <Texto variante="titulo1" tom="branco" style={{ textAlign: 'center', letterSpacing: 0.4 }}>
            Rede Confiança
          </Texto>
          <Texto variante="rotulo" tom="branco" style={{ opacity: 0.5, letterSpacing: 2.6, textAlign: 'center' }}>
            PORTAL DO COLABORADOR
          </Texto>
          <View style={{ flexDirection: 'row', gap: 8, marginTop: 18 }}>
            <Ponto v={pontos} atraso={0} />
            <Ponto v={pontos} atraso={0.8} />
            <Ponto v={pontos} atraso={0.6} />
          </View>
        </Animated.View>
      </View>
    </Animated.View>
  );
}
