/**
 * Nome clicável do colaborador (13/12/2026, users/colaborador.py): em qualquer tela, tocar no nome abre a ficha dele.
 * A API decide o que cada um vê (básico, equipe, gestão); aqui só o atalho. Sem `id`, é um texto comum.
 */
import { type Href, router } from 'expo-router';

import { Texto, type TextoProps } from '@/components/ui/texto';

export function abrirColaborador(id: number) {
  router.push(`/modulo/usuarios/colaborador/${id}` as Href);
}

export function NomeColaborador({ id, nome, children, ...resto }: Omit<TextoProps, 'onPress' | 'id'> & { id: number | null | undefined; nome: string }) {
  return (
    <Texto
      {...resto}
      onPress={id ? () => abrirColaborador(id) : undefined}
      suppressHighlighting={false}
      accessibilityRole={id ? 'link' : undefined}
      accessibilityHint={id ? 'Abre a ficha do colaborador' : undefined}>
      {nome}
      {children}
    </Texto>
  );
}
