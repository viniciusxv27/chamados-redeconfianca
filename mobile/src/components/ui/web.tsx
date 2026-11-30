/**
 * WebView tipada. A tipagem do react-native-webview 14 declara `class WebView<P = undefined>`, e
 * `WebViewProps & undefined` vira `never` no TypeScript atual — nenhuma prop passa. Aqui fica o
 * mesmo componente com as props certas e um ref com o que as telas usam.
 */
import type { ComponentType, Ref } from 'react';
import { WebView as WebViewBase, type WebViewProps } from 'react-native-webview';

export type ControleWeb = { goBack(): void; goForward(): void; reload(): void; injectJavaScript(codigo: string): void };

export const Web = WebViewBase as unknown as ComponentType<WebViewProps & { ref?: Ref<ControleWeb> }>;
export type { WebViewProps };
