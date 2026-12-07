/**
 * Rateio entre lojas por valor em R$ (como a web, financeiro/views.py:ler_rateio): cada loja recebe um valor e a
 * soma tem de bater com o valor do lançamento. A tela mostra ao vivo quanto falta (ou passou).
 * Como a web desde 02/12/2026, a linha pode ser "Outra loja (digitar)…": vai rateio_loja=outra + rateio_outra=<nome>
 * (o servidor troca pelo cadastro quando o nome é de uma loja liberada). Quem vê todas as lojas tem também os setores
 * do portal (grupo "Setores", 07/12/2026).
 */
import { Pressable, View } from 'react-native';

import { Botao, Campo, Icone, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { Loja } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { comAlfa } from '@/utils/formatar';

import { CampoValor, numeroDoTexto } from './pecas';

/** ``loja`` = OUTRA_LOJA quando a loja é digitada (o nome vai em ``outra``). */
export type LinhaRateio = { loja: number | null; valor: string; outra?: string };

/** Item "Outra loja (digitar)…" do seletor (o id das lojas do portal nunca é negativo). */
export const OUTRA_LOJA = -1;

type LojaRateio = Loja & { grupo?: string };

function chaveDaLinha(l: LinhaRateio) {
  if (l.loja === OUTRA_LOJA) {
    const nome = (l.outra ?? '').trim().replace(/\s+/g, ' ').toLowerCase();
    return nome ? `o:${nome}` : null;
  }
  return l.loja;
}

export function somaDoRateio(linhas: LinhaRateio[]) {
  return Math.round(linhas.reduce((s, l) => s + (numeroDoTexto(l.valor) || 0), 0) * 100) / 100;
}

/** Pronto para enviar? (2+ lojas, sem repetir, todo valor > 0 e soma = total) */
export function rateioOk(linhas: LinhaRateio[], total: number) {
  const usadas = linhas.filter((l) => l.loja != null || l.valor.trim());
  const lojas = usadas.map(chaveDaLinha);
  return (
    usadas.length >= 2 &&
    lojas.every((l) => l != null) &&
    new Set(lojas).size === lojas.length &&
    usadas.every((l) => numeroDoTexto(l.valor) > 0) &&
    Math.abs(somaDoRateio(usadas) - total) < 0.005
  );
}

/** Os campos que a web lê: rateio_loja[] (id ou "outra"), rateio_valor[] e rateio_outra[] (um por linha). */
export function corpoDoRateio(linhas: LinhaRateio[]) {
  const usadas = linhas.filter((l) => l.loja != null && l.valor.trim());
  return {
    rateio_loja: usadas.map((l) => (l.loja === OUTRA_LOJA ? 'outra' : l.loja!)),
    rateio_valor: usadas.map((l) => l.valor.trim()),
    rateio_outra: usadas.map((l) => (l.loja === OUTRA_LOJA ? (l.outra ?? '').trim() : '')),
  };
}

/** A linha do rateio que o título já tem (loja digitada à mão vem com id nulo e o nome). */
export function linhaDoRateio(r: { loja: { id: number | null; nome: string } }, valor: string): LinhaRateio {
  return r.loja.id == null ? { loja: OUTRA_LOJA, outra: r.loja.nome, valor } : { loja: r.loja.id, valor };
}

export function EditorRateio({
  lojas,
  linhas,
  aoMudar,
  total,
  outraLoja = true,
}: {
  lojas: LojaRateio[];
  linhas: LinhaRateio[];
  aoMudar: (l: LinhaRateio[]) => void;
  total: number;
  outraLoja?: boolean;
}) {
  const cores = useCores();
  const soma = somaDoRateio(linhas);
  const falta = Math.round((total - soma) * 100) / 100;
  const cor = Math.abs(falta) < 0.005 ? estado.sucesso : falta > 0 ? estado.alerta : estado.perigo;
  const restante = Math.max(falta, 0);

  function mudar(i: number, parte: Partial<LinhaRateio>) {
    aoMudar(linhas.map((l, j) => (j === i ? { ...l, ...parte } : l)));
  }

  return (
    <View className="gap-3">
      {linhas.map((l, i) => {
        const escolhidas = linhas.filter((_x, j) => j !== i).map((x) => x.loja);
        return (
          <View key={i} className="gap-2" style={{ padding: 12, borderRadius: raios.lg, backgroundColor: cores.superficie, borderWidth: 1, borderColor: cores.borda }}>
            <View className="flex-row items-center justify-between">
              <Texto variante="rotulo" tom="fraco">{`Loja ${i + 1}`}</Texto>
              {linhas.length > 2 ? (
                <Pressable onPress={() => aoMudar(linhas.filter((_x, j) => j !== i))} hitSlop={10} accessibilityLabel="Tirar esta loja">
                  <Icone nome="trash-outline" tamanho={18} cor={cores.texto3} />
                </Pressable>
              ) : null}
            </View>
            <Seletor
              rotulo="Loja ou setor"
              placeholder="Escolha a loja"
              itens={[
                ...lojas
                  .filter((x) => !escolhidas.includes(x.id))
                  .map((x) => ({ id: x.id, nome: x.nome, detalhe: x.grupo === 'Setores' ? 'Setor' : x.grupo === 'Sede' ? 'Sede' : undefined })),
                ...(outraLoja ? [{ id: OUTRA_LOJA, nome: 'Outra loja (digitar)…' }] : []),
              ]}
              valor={l.loja}
              aoEscolher={(id) => mudar(i, { loja: id })}
            />
            {l.loja === OUTRA_LOJA ? (
              <Campo rotulo="Nome da outra loja" value={l.outra ?? ''} onChangeText={(v) => mudar(i, { outra: v })} maxLength={120} />
            ) : null}
            <CampoValor rotulo="Valor desta loja (R$)" valor={l.valor} aoMudar={(v) => mudar(i, { valor: v })} />
            {!l.valor.trim() && restante > 0 ? (
              <Texto variante="legenda" tom="marca" onPress={() => mudar(i, { valor: restante.toFixed(2).replace('.', ',') })}>
                {`Usar o que falta (${reais(restante)})`}
              </Texto>
            ) : null}
          </View>
        );
      })}
      <View className="flex-row items-center justify-between gap-3" style={{ padding: 12, borderRadius: raios.lg, backgroundColor: comAlfa(cor, 0.1) }}>
        <View className="flex-1 gap-0.5">
          <Texto variante="legenda" style={{ color: cor }}>{`Soma ${reais(soma)} de ${reais(total)}`}</Texto>
          <Texto variante="corpoForte" style={{ color: cor }}>
            {Math.abs(falta) < 0.005 ? 'Bateu: pode salvar.' : falta > 0 ? `Faltam ${reais(falta)}` : `Passou ${reais(-falta)}`}
          </Texto>
        </View>
        {outraLoja || linhas.length < lojas.length ? (
          <Botao titulo="Mais uma loja" icone="add" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => aoMudar([...linhas, { loja: null, valor: '' }])} />
        ) : null}
      </View>
    </View>
  );
}
