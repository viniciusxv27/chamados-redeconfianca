import { type ErrorBoundaryProps, Stack } from 'expo-router';
import { View } from 'react-native';

import { BarraDetalhe, EstadoErro, Tela } from '@/components/ui';

import { useCores } from '@/providers/tema';

/**
 * Pilha dos módulos do portal (Impulso, Ponto, Contracheque…). Cada módulo tem
 * a sua pasta: src/app/modulo/<chave>/index.tsx e as telas de detalhe dele.
 * Fica dentro do Stack.Protected da raiz — só abre logado e sem bloqueio.
 */
export default function LayoutModulos() {
  const cores = useCores();
  return <Stack screenOptions={{ headerShown: false, animation: 'ios_from_right', contentStyle: { backgroundColor: cores.fundo } }} />;
}

/**
 * Rede de segurança dos módulos: um erro ao desenhar qualquer tela de módulo mostra esta tela com
 * "Tentar de novo" em vez de fechar o app (no app da loja um erro de tela derruba o aplicativo).
 */
export function ErrorBoundary({ error, retry }: ErrorBoundaryProps) {
  return (
    <Tela>
      <BarraDetalhe titulo="Algo deu errado" />
      <View style={{ flex: 1 }}>
        <EstadoErro mensagem={`Esta tela teve um problema e não abriu. ${error?.message ? `(${error.message.slice(0, 140)})` : ''}`} aoTentar={() => void retry()} />
      </View>
    </Tela>
  );
}
