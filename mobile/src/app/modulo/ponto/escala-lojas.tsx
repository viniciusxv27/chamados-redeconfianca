/**
 * Horário das lojas (/ponto/escala/lojas/ da web, 10/12/2026): loja de rua (horário único) ou de shopping
 * (2 turnos) e o abrir/fechar de cada dia. É com ele que a escala avisa loja descoberta e uma pessoa só.
 * Editar = grupos.editar na loja (a própria view da web confere).
 */
import { useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { CampoHora, EscolhaEmChips } from '@/components/modulos/ponto/campos';
import { Alternar, Folha } from '@/components/modulos/ponto/folha';
import { Botao, Cartao, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useHorariosLojas, useSalvarHorarioLoja } from '@/hooks/modulos/ponto-escala';
import { mensagemDoErro } from '@/services/api';
import type { HorarioDaLoja } from '@/services/modulos/ponto-escala';

type DiaEditado = { i: number; nome: string; fechada: boolean; abre: string; fecha: string };

export default function HorarioDasLojas() {
  const { data, isPending, isError, error, refetch, isRefetching } = useHorariosLojas();
  const salvar = useSalvarHorarioLoja();
  const [editando, setEditando] = useState<{ loja: HorarioDaLoja; tipo: string; dias: DiaEditado[] } | null>(null);
  const [erro, setErro] = useState('');

  function abrir(l: HorarioDaLoja) {
    setErro('');
    setEditando({ loja: l, tipo: l.tipo ?? 'RUA', dias: l.dias.map((d) => ({ i: d.i, nome: d.nome, fechada: d.fechada, abre: d.abre ?? '', fecha: d.fecha ?? '' })) });
  }

  function mudar(i: number, campo: keyof DiaEditado, valor: string | boolean) {
    setEditando((e) => (e ? { ...e, dias: e.dias.map((d) => (d.i === i ? { ...d, [campo]: valor } : d)) } : e));
  }

  function gravar() {
    if (!editando) return;
    const ruim = editando.dias.find((d) => !d.fechada && [d.abre, d.fecha].some((h) => h && !/^\d{2}:\d{2}$/.test(h)));
    if (ruim) return setErro(`Confira os horários de ${ruim.nome} (HH:MM).`);
    salvar.mutate(
      { id: editando.loja.id, tipo: editando.tipo, dias: editando.dias.map((d) => ({ i: d.i, fechada: d.fechada, abre: d.abre, fecha: d.fecha })) },
      { onSuccess: (r) => (setEditando(null), Alert.alert('Horário da loja', r.mensagem)), onError: (e) => setErro(mensagemDoErro(e)) },
    );
  }

  return (
    <TelaModulo titulo="Horário das lojas" subtitulo="Rua: horário único · Shopping: 2 turnos" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <Texto variante="legenda" tom="suave">
            {`${data.configuradas} de ${data.lojas.length} loja(s) com horário. Sem o horário, a escala não avisa loja descoberta nem uma pessoa só.`}
          </Texto>
          {data.lojas.length ? (
            data.lojas.map((l, n) => (
              <Entrada key={l.id} indice={n < 8 ? n : 0}>
                <Cartao onPress={l.pode_editar ? () => abrir(l) : undefined} acessibilidade={`Horário de ${l.nome}`} style={{ padding: 14, gap: 6 }}>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="corpoForte" className="flex-1">
                      {l.nome}
                    </Texto>
                    <Selo texto={l.configurada ? (l.tipo === 'SHOPPING' ? 'Shopping' : 'Rua') : 'Sem horário'} cor={l.configurada ? estado.info : estado.alerta} />
                  </View>
                  {l.configurada ? (
                    <Texto variante="legenda" tom="suave">
                      {l.dias.map((d) => `${d.nome.slice(0, 3)} ${d.fechada || !d.abre ? 'fechada' : `${d.abre}–${d.fecha}`}`).join(' · ')}
                    </Texto>
                  ) : null}
                  {l.pode_editar ? (
                    <Texto variante="legenda" tom="fraco">
                      Toque para editar
                    </Texto>
                  ) : null}
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="storefront-outline" titulo="Nenhuma loja" texto="As lojas que você vê na escala aparecem aqui." />
          )}
        </>
      ) : null}

      <Folha aberta={!!editando} titulo={editando ? `Horário · ${editando.loja.nome}` : 'Horário'} aoFechar={() => setEditando(null)}>
        {editando ? (
          <>
            <EscolhaEmChips rotulo="Tipo de loja" opcoes={(data?.tipos ?? []).map((t) => ({ valor: t.valor, rotulo: t.rotulo }))} valor={editando.tipo} aoEscolher={(v) => setEditando({ ...editando, tipo: v })} />
            <ScrollView style={{ maxHeight: 380 }} contentContainerStyle={{ gap: 12 }} keyboardShouldPersistTaps="handled">
              {editando.dias.map((d) => (
                <View key={d.i} className="gap-2">
                  <Alternar rotulo={`${d.nome}: fechada`} valor={d.fechada} aoMudar={(v) => mudar(d.i, 'fechada', v)} />
                  {!d.fechada ? (
                    <View className="flex-row gap-2">
                      <View className="flex-1">
                        <CampoHora rotulo="Abre" valor={d.abre} aoMudar={(v) => mudar(d.i, 'abre', v)} />
                      </View>
                      <View className="flex-1">
                        <CampoHora rotulo="Fecha" valor={d.fecha} aoMudar={(v) => mudar(d.i, 'fecha', v)} />
                      </View>
                    </View>
                  ) : null}
                </View>
              ))}
            </ScrollView>
            {erro ? (
              <Texto variante="legenda" tom="perigo">
                {erro}
              </Texto>
            ) : null}
            <Botao titulo="Salvar horário" icone="save-outline" carregando={salvar.isPending} onPress={gravar} />
          </>
        ) : null}
      </Folha>
    </TelaModulo>
  );
}
