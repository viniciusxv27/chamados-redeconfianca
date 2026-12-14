/** "Agendadas para hoje" (14/12/2026): o botão chamativo e a agenda do dia por loja, podendo trocar o dia. */
import { useState } from 'react';
import { View } from 'react-native';

import { CartaoVenda, COR_ACOMP_FIBRAS } from '@/components/modulos/acompanhamento_fibras/pecas';
import { isoDaData, mascaraData } from '@/components/modulos/cartoes/pecas';
import { Botao, BotaoIcone, Campo, Cartao, EstadoVazio, Icone, Pressionavel, Texto } from '@/components/ui';
import type { AgendaDoDia } from '@/services/modulos/acompanhamento_fibras';

function somarDias(iso: string, dias: number) {
  const [a, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(a!, m! - 1, d! + dias)).toISOString().slice(0, 10);
}

export function BotaoAgenda({ total, aoTocar }: { total: number; aoTocar: () => void }) {
  return (
    <Pressionavel
      onPress={aoTocar}
      vibrar
      escala={0.98}
      accessibilityLabel={`Agendadas para hoje: ${total}`}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 12, padding: 16, borderRadius: 16, backgroundColor: COR_ACOMP_FIBRAS }}>
      <Icone nome="calendar" tamanho={24} cor="#FFFFFF" />
      <Texto variante="corpoForte" tom="branco" className="flex-1">
        Agendadas para hoje
      </Texto>
      <Texto variante="titulo2" tom="branco">
        {String(total)}
      </Texto>
      <Icone nome="chevron-forward" tamanho={20} cor="#FFFFFF" />
    </Pressionavel>
  );
}

export function AgendaFibras({ agenda, aoMudarDia, aoVoltar }: { agenda: AgendaDoDia; aoMudarDia: (dia: string) => void; aoVoltar: () => void }) {
  const [texto, setTexto] = useState('');
  const [a, m, d] = agenda.dia.split('-');
  return (
    <View className="gap-4">
      <Cartao style={{ padding: 14, gap: 12, borderLeftWidth: 4, borderLeftColor: COR_ACOMP_FIBRAS }}>
        <View className="flex-row items-center gap-2">
          <BotaoIcone icone="chevron-back" rotulo="Dia anterior" onPress={() => aoMudarDia(somarDias(agenda.dia, -1))} />
          <View className="flex-1 items-center">
            <Texto variante="titulo3">{`${d}/${m}/${a}`}</Texto>
            <Texto variante="legenda" tom="suave">
              {[agenda.quando, agenda.semana].filter(Boolean).join(' · ')}
            </Texto>
          </View>
          <BotaoIcone icone="chevron-forward" rotulo="Dia seguinte" onPress={() => aoMudarDia(somarDias(agenda.dia, 1))} />
        </View>
        <Campo
          icone="calendar-outline"
          placeholder="Ir para DD/MM/AAAA"
          keyboardType="number-pad"
          maxLength={10}
          value={texto}
          onChangeText={(v) => {
            const t = mascaraData(v);
            const iso = isoDaData(t);
            setTexto(iso ? '' : t);
            if (iso) aoMudarDia(iso);
          }}
        />
        <Texto variante="legenda" tom="suave" className="text-center">
          {`${agenda.total} agendada${agenda.total === 1 ? '' : 's'} · ${agenda.a_instalar} a instalar · ${agenda.instaladas} instalada${agenda.instaladas === 1 ? '' : 's'}${agenda.canceladas ? ` · ${agenda.canceladas} cancelada${agenda.canceladas === 1 ? '' : 's'}` : ''}`}
        </Texto>
        <Botao titulo="Voltar ao quadro" icone="grid-outline" variante="secundario" tamanho="sm" onPress={aoVoltar} />
      </Cartao>
      {agenda.lojas.map((l) => (
        <View key={l.nome} className="gap-3">
          <Texto variante="titulo3">{`${l.nome} (${l.itens.length})`}</Texto>
          {l.itens.map((f) => (
            <CartaoVenda key={f.id} f={f} mostrarLoja={false} />
          ))}
        </View>
      ))}
      {!agenda.total ? <EstadoVazio icone="calendar-outline" titulo="Nada agendado" texto="Nenhuma instalação marcada para este dia com esse filtro." /> : null}
    </View>
  );
}
