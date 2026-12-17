/**
 * Contatos do ADM (/contatos/ da web): quem resolve o quê no administrativo. Supervisão primeiro, num tópico
 * separado; abaixo, os setores com quem responde por eles. Busca por assunto (férias, fibra, contas a pagar) e
 * filtro por setor, na hora. Quem edita (SUPERADMIN e gestores) toca no cartão para editar e tem os atalhos.
 */
import { useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { AZUL_CONTATOS, CabecalhoSetor, CartaoContato, casa, doSetor, irPara, normalizar } from '@/components/modulos/contatos/pecas';
import { Botao, Campo, Chip, Entrada, EstadoVazio, Texto } from '@/components/ui';
import { useContatos } from '@/hooks/modulos/contatos';
import type { Contato } from '@/services/modulos/contatos';

export default function Contatos() {
  const params = useLocalSearchParams<{ q?: string }>();
  const [busca, setBusca] = useState(typeof params.q === 'string' ? params.q : '');
  const [setor, setSetor] = useState<number | null>(null);
  const { data, isPending, isError, error, refetch, isRefetching } = useContatos();

  const palavras = useMemo(() => normalizar(busca).split(' ').filter(Boolean), [busca]);
  const filtrando = palavras.length > 0 || setor !== null;
  const passa = (c: Contato) => casa(c, palavras) && (setor === null || doSetor(c, setor));
  const editar = data?.editor ? (c: Contato) => irPara('/modulo/contatos/contato', { id: String(c.id) }) : undefined;

  const supervisao = data ? data.supervisao.filter(passa) : [];
  const setores = data ? data.setores.map((s) => ({ ...s, visiveis: s.contatos.filter(passa) })).filter((s) => s.visiveis.length || (!filtrando && data.editor) || (!palavras.length && setor === s.id)) : [];
  const achados = supervisao.length + setores.reduce((n, s) => n + s.visiveis.length, 0);

  return (
    <TelaModulo titulo="Contatos do ADM" subtitulo="Quem resolve o quê no administrativo" carregando={isPending} erro={isError && !data ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          {data.editor ? (
            <View className="gap-2">
              <Botao titulo="Novo contato" icone="person-add-outline" onPress={() => irPara('/modulo/contatos/contato')} />
              <View className="flex-row gap-2">
                <View className="flex-1">
                  <Botao titulo="Setores" icone="albums-outline" variante="secundario" tamanho="sm" onPress={() => irPara('/modulo/contatos/setores')} />
                </View>
                <View className="flex-1">
                  <Botao titulo="Organizar" icone="swap-vertical-outline" variante="secundario" tamanho="sm" onPress={() => irPara('/modulo/contatos/organizar')} />
                </View>
              </View>
              {data.superadmin ? <Botao titulo="Gestores dos contatos" icone="people-outline" variante="fantasma" tamanho="sm" onPress={() => irPara('/modulo/contatos/gestores')} /> : null}
            </View>
          ) : null}

          <Campo icone="search" placeholder="Buscar por assunto ou nome (férias, fibra, contas a pagar…)" value={busca} onChangeText={setBusca} autoCorrect={false} returnKeyType="search" />
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            <Chip rotulo="Todos" ativo={setor === null} onPress={() => setSetor(null)} />
            {data.setores.map((s) => (
              <Chip key={s.id} rotulo={s.nome} ativo={setor === s.id} onPress={() => setSetor(setor === s.id ? null : s.id)} />
            ))}
          </ScrollView>
          <Texto variante="rotulo" tom="fraco">
            {filtrando ? `${achados} DE ${data.total} CONTATO(S)` : `${data.total} CONTATO(S)`}
          </Texto>

          {supervisao.length ? (
            <View className="gap-3">
              <CabecalhoSetor s={{ nome: 'Supervisão', cor: AZUL_CONTATOS, icone: 'star-outline', chefia: [] }} quantos={supervisao.length} />
              {supervisao.map((c, i) => (
                <Entrada key={c.id} indice={i}>
                  <CartaoContato c={c} destaque aoEditar={editar ? () => editar(c) : undefined} />
                </Entrada>
              ))}
            </View>
          ) : null}

          {setores.map((s) => (
            <View key={s.id} className="gap-3">
              <CabecalhoSetor s={s} quantos={s.visiveis.length} />
              {s.visiveis.length ? (
                s.visiveis.map((c, i) => (
                  <Entrada key={c.id} indice={i}>
                    <CartaoContato c={c} aoEditar={editar ? () => editar(c) : undefined} />
                  </Entrada>
                ))
              ) : (
                <Texto variante="legenda" tom="fraco">
                  Ninguém neste setor ainda.
                </Texto>
              )}
            </View>
          ))}

          {!achados && (filtrando || !setores.length) ? (
            <EstadoVazio icone="call-outline" titulo="Nenhum contato" texto={filtrando ? 'Nada com esta busca. Tente outro assunto.' : 'Os contatos do ADM aparecem aqui.'} />
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
