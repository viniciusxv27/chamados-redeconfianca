/**
 * Escolher uma ou várias pessoas (ativas) com busca — atribuir no chamado, cópia, "para uma pessoa",
 * destinatários de comunicado, membros de grupo. As escolhidas aparecem em pílulas no topo.
 */
import { useEffect, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';

import { Avatar, Campo, Icone, Pressionavel, Texto } from '@/components/ui';
import { marca, raios } from '@/constants/theme';
import { usePessoasBusca } from '@/hooks/consultas';
import { useCores } from '@/providers/tema';
import type { Pessoa } from '@/services/tipos';
import { comAlfa } from '@/utils/formatar';

export function EscolherPessoas({
  escolhidas,
  aoMudar,
  multiplas = true,
  rotulo,
}: {
  escolhidas: Pessoa[];
  aoMudar: (lista: Pessoa[]) => void;
  multiplas?: boolean;
  rotulo?: string;
}) {
  const cores = useCores();
  const [texto, setTexto] = useState('');
  const [busca, setBusca] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setBusca(texto.trim()), 300);
    return () => clearTimeout(t);
  }, [texto]);
  const resultado = usePessoasBusca(busca, busca.length >= 2);
  const ids = new Set(escolhidas.map((p) => p.id));

  function alternar(p: Pessoa) {
    if (ids.has(p.id)) aoMudar(escolhidas.filter((x) => x.id !== p.id));
    else aoMudar(multiplas ? [...escolhidas, p] : [p]);
    if (!multiplas) setTexto('');
  }

  return (
    <View style={{ gap: 10 }}>
      {rotulo ? (
        <Texto variante="legenda" tom="suave">
          {rotulo}
        </Texto>
      ) : null}
      {escolhidas.length ? (
        <View className="flex-row flex-wrap gap-2">
          {escolhidas.map((p) => (
            <Pressionavel
              key={p.id}
              onPress={() => alternar(p)}
              accessibilityLabel={`Tirar ${p.nome}`}
              style={{ flexDirection: 'row', alignItems: 'center', gap: 6, paddingLeft: 4, paddingRight: 10, height: 32, borderRadius: raios.pilula, backgroundColor: comAlfa(marca[500], 0.12) }}>
              <Avatar nome={p.nome} foto={p.foto} tamanho={24} />
              <Texto variante="legenda" style={{ color: marca[600] }} numberOfLines={1}>
                {p.primeiro_nome}
              </Texto>
              <Icone nome="close" tamanho={14} cor={marca[600]} />
            </Pressionavel>
          ))}
        </View>
      ) : null}
      <Campo icone="search" placeholder="Buscar pelo nome (2 letras ou mais)" value={texto} onChangeText={setTexto} autoCorrect={false} autoCapitalize="none" />
      {busca.length >= 2 ? (
        resultado.isFetching && !resultado.data ? (
          <ActivityIndicator color={marca[500]} />
        ) : (
          <View style={{ gap: 2 }}>
            {(resultado.data ?? []).slice(0, 20).map((p) => {
              const marcada = ids.has(p.id);
              return (
                <Pressionavel
                  key={p.id}
                  onPress={() => alternar(p)}
                  vibrar
                  escala={0.98}
                  accessibilityState={{ selected: marcada }}
                  style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 8, paddingVertical: 10, borderRadius: raios.md, backgroundColor: marcada ? comAlfa(marca[500], 0.1) : 'transparent' }}>
                  <Avatar nome={p.nome} foto={p.foto} tamanho={34} />
                  <View className="flex-1">
                    <Texto variante="corpoForte" numberOfLines={1}>
                      {p.nome}
                    </Texto>
                    <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                      {p.setor ?? 'Sem setor'}
                    </Texto>
                  </View>
                  <Icone nome={marcada ? 'checkmark-circle' : 'ellipse-outline'} tamanho={22} cor={marcada ? marca[500] : cores.texto3} />
                </Pressionavel>
              );
            })}
            {!(resultado.data ?? []).length ? (
              <Texto tom="fraco" className="py-3 text-center">
                Ninguém encontrado.
              </Texto>
            ) : null}
          </View>
        )
      ) : null}
    </View>
  );
}
