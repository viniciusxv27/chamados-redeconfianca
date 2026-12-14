/** Filtros das telas de resultado: dia com setas, escolhas em folha de baixo e os campos extras de cada página. */
import { useState } from 'react';
import { View } from 'react-native';

import { CampoDataBr, dataBr, isoDeBr } from '@/components/modulos/fibras/pecas';
import { BotaoIcone, Campo, Chip, Pressionavel, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { fontes } from '@/constants/theme';
import type { Opcao } from '@/services/modulos/vendas';
import type { CampoExtra, Filtros, OpcaoAtiva } from '@/services/modulos/vendas_gestao';

/** O <select> com valor em texto: "Todos" entra quando a lista não traz a opção vazia. */
export function SeletorTexto({ rotulo, opcoes, valor, aoMudar, todos = 'Todos' }: { rotulo: string; opcoes: Opcao[]; valor: string; aoMudar: (v: string) => void; todos?: string | null }) {
  const lista = todos === null || opcoes.some((o) => o.valor === '') ? opcoes : [{ valor: '', rotulo: todos }, ...opcoes];
  const indice = lista.findIndex((o) => o.valor === valor);
  return <Seletor rotulo={rotulo} placeholder="Escolha" itens={lista.map((o, i) => ({ id: i, nome: o.rotulo }))} valor={indice < 0 ? null : indice} aoEscolher={(i) => aoMudar(lista[i].valor)} />;
}

function andar(iso: string, dias: number) {
  const [a, m, d] = iso.split('-').map(Number);
  const n = new Date(Date.UTC(a, m - 1, d + dias));
  return n.toISOString().slice(0, 10);
}

/** Dia da consulta: setas para andar e toque na data para digitar outra. Nunca passa de hoje. */
export function EscolherDia({ data, hoje, aoMudar }: { data: string; hoje: string; aoMudar: (iso: string) => void }) {
  const [digitado, setDigitado] = useState<string | null>(null);
  const iso = digitado == null ? '' : isoDeBr(digitado);
  const mudar = (v: string) => {
    setDigitado(v);
    const novo = isoDeBr(v);
    if (novo && novo <= hoje && !Number.isNaN(Date.parse(novo))) {
      aoMudar(novo);
      setDigitado(null);
    }
  };
  return (
    <View className="gap-2">
      <View className="flex-row items-center justify-between">
        <BotaoIcone icone="chevron-back" rotulo="Dia anterior" onPress={() => aoMudar(andar(data, -1))} />
        <Pressionavel onPress={() => setDigitado(digitado == null ? '' : null)} accessibilityLabel={`Trocar o dia, hoje em ${dataBr(data)}`} style={{ alignItems: 'center', paddingHorizontal: 12, paddingVertical: 6 }}>
          <Texto variante="titulo3">{dataBr(data)}</Texto>
          <Texto variante="legenda" tom="fraco">
            {data === hoje ? 'hoje' : 'toque para escolher'}
          </Texto>
        </Pressionavel>
        {data < hoje ? <BotaoIcone icone="chevron-forward" rotulo="Próximo dia" onPress={() => aoMudar(andar(data, 1))} /> : <View style={{ width: 44 }} />}
      </View>
      {digitado != null ? (
        <View className="gap-2">
          <CampoDataBr rotulo="Outro dia" valor={digitado} aoMudar={mudar} erro={iso && iso > hoje ? 'Só até hoje.' : null} />
          {data !== hoje ? (
            <View className="flex-row">
              <Chip
                rotulo="Voltar para hoje"
                ativo={false}
                onPress={() => {
                  aoMudar(hoje);
                  setDigitado(null);
                }}
              />
            </View>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

export function Abas({ itens, aoMudar }: { itens: OpcaoAtiva[]; aoMudar: (v: string) => void }) {
  if (itens.length < 2) return null;
  return (
    <View className="flex-row flex-wrap gap-2">
      {itens.map((v) => (
        <Chip key={v.valor} rotulo={v.rotulo} ativo={v.ativo} onPress={() => aoMudar(v.valor)} />
      ))}
    </View>
  );
}

/** Os campos que só aquela página tem (busca, situação, período…), como o formulário extra da web. */
export function Extras({ campos, valores, aoMudar }: { campos: CampoExtra[]; valores: Filtros; aoMudar: (nome: string, v: string) => void }) {
  return (
    <>
      {campos
        .filter((c) => c.tipo !== 'oculto')
        .map((c) => {
          const valor = valores[c.nome] ?? c.valor ?? '';
          if (c.tipo === 'select') return <SeletorTexto key={c.nome} rotulo={c.rotulo} opcoes={c.opcoes} valor={valor} aoMudar={(v) => aoMudar(c.nome, v)} />;
          if (c.tipo === 'data') return <CampoDataExtra key={c.nome} rotulo={c.rotulo} iso={valor} aoMudar={(v) => aoMudar(c.nome, v)} />;
          return <Campo key={c.nome} rotulo={c.rotulo} defaultValue={valor} onEndEditing={(e) => aoMudar(c.nome, e.nativeEvent.text.trim())} returnKeyType="search" autoCorrect={false} />;
        })}
    </>
  );
}

export function CampoDataExtra({ rotulo, iso, aoMudar }: { rotulo: string; iso: string; aoMudar: (iso: string) => void }) {
  const [texto, setTexto] = useState(dataBr(iso));
  return (
    <CampoDataBr
      rotulo={rotulo}
      valor={texto}
      aoMudar={(v) => {
        setTexto(v);
        const novo = isoDeBr(v);
        if (novo || !v) aoMudar(novo);
      }}
    />
  );
}

/** "Filtros · 2" — abre a folha com as escolhas. */
export function BotaoFiltros({ quantos, aoAbrir, resumo }: { quantos: number; aoAbrir: () => void; resumo?: string }) {
  return (
    <View className="flex-row items-center gap-3">
      <Chip rotulo={quantos ? `Filtros · ${quantos}` : 'Filtros'} ativo={quantos > 0} onPress={aoAbrir} />
      {resumo ? (
        <Texto variante="legenda" tom="fraco" className="flex-1" numberOfLines={2} style={{ fontFamily: fontes.media }}>
          {resumo}
        </Texto>
      ) : null}
    </View>
  );
}
