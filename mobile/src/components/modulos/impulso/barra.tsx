import { useEffect, useState } from 'react';
import { Animated, Easing, View } from 'react-native';

import { useCores } from '@/providers/tema';

/** Barra de progresso que enche ao aparecer (0–100). Animated do React Native: o Reanimated perde o estilo fixo no Android ao animar `width`. */
export function BarraProgresso({ pct, cor, altura = 8 }: { pct: number; cor: string; altura?: number }) {
  const cores = useCores();
  const [largura] = useState(() => new Animated.Value(0));
  const alvo = Math.max(0, Math.min(100, pct || 0));
  useEffect(() => {
    const enche = Animated.timing(largura, { toValue: alvo, duration: 700, easing: Easing.out(Easing.cubic), useNativeDriver: false });
    enche.start();
    return () => enche.stop();
  }, [alvo, largura]);
  return (
    <View style={{ height: altura, borderRadius: altura / 2, backgroundColor: cores.superficie3, overflow: 'hidden' }}>
      <Animated.View style={[{ height: altura, borderRadius: altura / 2, backgroundColor: cor }, { width: largura.interpolate({ inputRange: [0, 100], outputRange: ['0%', '100%'] }) }]} />
    </View>
  );
}
