/** Peças das telas de gestão do Ponto: escolha por texto, navegação de período e cartão de número. */
import { View } from 'react-native';

import { BotaoIcone, Cartao, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { fontes } from '@/constants/theme';

export const NOMES_MES = ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'];

/** O Seletor do app trabalha com id numérico: aqui a escolha é por valor de texto (setor, '__sem__'…). */
export function SeletorTexto({
  rotulo,
  placeholder,
  opcoes,
  valor,
  aoEscolher,
  todos = 'Todos',
}: {
  rotulo: string;
  placeholder?: string;
  opcoes: { valor: string; nome: string; detalhe?: string | null }[];
  valor: string;
  aoEscolher: (v: string) => void;
  /** Rótulo da opção "sem filtro" (valor ''). Passe null para não ter. */
  todos?: string | null;
}) {
  const lista = [...(todos ? [{ valor: '', nome: todos }] : []), ...opcoes];
  const itens = lista.map((o, i) => ({ id: i + 1, nome: o.nome, detalhe: 'detalhe' in o && o.detalhe ? o.detalhe : undefined }));
  const atual = lista.findIndex((o) => o.valor === valor);
  return (
    <Seletor
      rotulo={rotulo}
      placeholder={placeholder ?? todos ?? 'Escolha'}
      itens={itens}
      valor={atual >= 0 ? atual + 1 : null}
      aoEscolher={(id) => aoEscolher(lista[id - 1]?.valor ?? '')}
    />
  );
}

/** ◀ rótulo ▶ — semana, dia ou mês. */
export function NavegaPeriodo({ rotulo, detalhe, aoVoltar, aoAvancar, podeAvancar = true }: { rotulo: string; detalhe?: string; aoVoltar: () => void; aoAvancar: () => void; podeAvancar?: boolean }) {
  return (
    <Cartao style={{ paddingVertical: 10, paddingHorizontal: 10, flexDirection: 'row', alignItems: 'center', gap: 8 }}>
      <BotaoIcone icone="chevron-back" rotulo="Anterior" onPress={aoVoltar} />
      <View className="flex-1 items-center">
        <Texto variante="corpoForte" style={{ textTransform: 'capitalize' }}>
          {rotulo}
        </Texto>
        {detalhe ? (
          <Texto variante="legenda" tom="fraco">
            {detalhe}
          </Texto>
        ) : null}
      </View>
      {podeAvancar ? <BotaoIcone icone="chevron-forward" rotulo="Próximo" onPress={aoAvancar} /> : <View style={{ width: 40 }} />}
    </Cartao>
  );
}

/** Número pequeno (os contadores do topo das telas de gestão). */
export function Numero({ rotulo, valor, cor }: { rotulo: string; valor: string | number; cor?: string }) {
  return (
    <Cartao style={{ flexBasis: '30%', flexGrow: 1, paddingVertical: 12, paddingHorizontal: 12, gap: 2 }}>
      <Texto variante="titulo3" style={{ color: cor, fontFamily: fontes.negrito, fontVariant: ['tabular-nums'] }}>
        {String(valor)}
      </Texto>
      <Texto variante="legenda" tom="fraco" numberOfLines={2}>
        {rotulo}
      </Texto>
    </Cartao>
  );
}
