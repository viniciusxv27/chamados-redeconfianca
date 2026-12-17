/** Peças do módulo Contatos do ADM: cartão do contato, ações do aparelho, cabeçalho do setor e a busca. */
import { router, type Href } from 'expo-router';
import { Linking, View } from 'react-native';

import { Avatar, Cartao, Icone, type NomeIcone, Pressionavel, Selo, Texto } from '@/components/ui';
import { fontes } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { Contato, SetorContatos } from '@/services/modulos/contatos';
import { comAlfa } from '@/utils/formatar';

export const AZUL_CONTATOS = '#2563EB';
export const WHATSAPP = '#25D366';

export function irPara(pathname: string, params?: Record<string, string>) {
  router.push({ pathname, params } as unknown as Href);
}

/** Igual ao ``norm`` da web (contatos_adm/carga.py): minúsculas, sem acento, espaços simples. */
export function normalizar(texto: string) {
  return texto
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(' ');
}

/** Todas as palavras da busca precisam estar no contato (nome, cargo, setor, região, o que resolve). */
export function casa(c: Contato, palavras: string[]) {
  return palavras.every((p) => c.busca.includes(p));
}

/** Contato pertence ao setor quando é dele ou responde por ele (o filtro da web usa os dois). */
export function doSetor(c: Contato, setor: number) {
  return c.setor === setor || c.responde.some((s) => s.id === setor);
}

function Acao({ icone, rotulo, cor, url }: { icone: NomeIcone; rotulo: string; cor: string; url: string }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={() => void Linking.openURL(url)}
      vibrar
      escala={0.95}
      accessibilityRole="button"
      accessibilityLabel={rotulo}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 12, height: 34, borderRadius: 17, backgroundColor: comAlfa(cor, 0.12), borderWidth: 1, borderColor: comAlfa(cor, 0.25) }}>
      <Icone nome={icone} tamanho={16} cor={cor} />
      <Texto variante="legenda" style={{ fontFamily: fontes.seminegrito, color: cores.texto }}>
        {rotulo}
      </Texto>
    </Pressionavel>
  );
}

/** Só o que o próprio contato publica (o servidor nunca manda o telefone/e-mail do cadastro). */
export function AcoesContato({ c }: { c: Contato }) {
  if (!c.ligar && !c.whatsapp && !c.email) return null;
  return (
    <View className="flex-row flex-wrap gap-2">
      {c.whatsapp ? <Acao icone="logo-whatsapp" rotulo="WhatsApp" cor={WHATSAPP} url={`https://wa.me/${c.whatsapp}`} /> : null}
      {c.ligar ? <Acao icone="call-outline" rotulo={c.telefone ?? 'Ligar'} cor={AZUL_CONTATOS} url={`tel:${c.ligar}`} /> : null}
      {c.email ? <Acao icone="mail-outline" rotulo="E-mail" cor="#7C3AED" url={`mailto:${c.email}`} /> : null}
    </View>
  );
}

export function CartaoContato({ c, destaque, aoEditar }: { c: Contato; destaque?: boolean; aoEditar?: () => void }) {
  const cores = useCores();
  return (
    <Cartao
      onPress={aoEditar}
      acessibilidade={aoEditar ? `Editar ${c.nome}` : undefined}
      style={{ padding: 14, gap: 10, borderLeftWidth: 4, borderLeftColor: c.cor, opacity: c.saiu ? 0.6 : 1 }}>
      <View className="flex-row items-center gap-3">
        <Avatar nome={c.nome} foto={c.foto} tamanho={destaque ? 52 : 46} borda={c.cor} />
        <View className="flex-1">
          <Texto variante="corpoForte" numberOfLines={1}>
            {c.nome}
          </Texto>
          {c.cargo ? (
            <Texto variante="legenda" tom="suave" numberOfLines={1}>
              {c.cargo}
            </Texto>
          ) : null}
          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
            {[c.setor_nome, c.regiao].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        {aoEditar ? <Icone nome="create-outline" tamanho={18} cor={cores.texto3} /> : null}
      </View>
      {c.saiu ? <Selo texto="Saiu da empresa (só quem edita vê)" cor="#6B7280" /> : null}
      {c.responde.length ? (
        <View className="flex-row flex-wrap gap-1.5">
          <Texto variante="legenda" tom="fraco">
            Responde por:
          </Texto>
          {c.responde.map((s) => (
            <Selo key={s.id} texto={s.nome} cor={s.cor} />
          ))}
        </View>
      ) : null}
      {c.itens.length ? (
        <View className="flex-row flex-wrap gap-1.5">
          {c.itens.map((item, i) => (
            <View key={`${i}-${item}`} style={{ paddingHorizontal: 10, paddingVertical: 4, borderRadius: 12, backgroundColor: comAlfa(c.cor, 0.1) }}>
              <Texto variante="legenda" style={{ color: cores.texto2 }}>
                {item}
              </Texto>
            </View>
          ))}
        </View>
      ) : null}
      <AcoesContato c={c} />
    </Cartao>
  );
}

export function CabecalhoSetor({ s, quantos }: { s: Pick<SetorContatos, 'nome' | 'cor' | 'icone' | 'chefia'>; quantos: number }) {
  return (
    <View className="flex-row items-center gap-3">
      <View style={{ width: 36, height: 36, borderRadius: 18, alignItems: 'center', justifyContent: 'center', backgroundColor: comAlfa(s.cor, 0.15) }}>
        <Icone nome={s.icone as NomeIcone} tamanho={18} cor={s.cor} />
      </View>
      <View className="flex-1">
        <Texto variante="corpoForte" numberOfLines={1}>
          {s.nome}
        </Texto>
        <Texto variante="legenda" tom="fraco" numberOfLines={1}>
          {[`${quantos} pessoa(s)`, s.chefia.length ? `Supervisão: ${s.chefia.map((p) => p.nome).join(', ')}` : null].filter(Boolean).join(' · ')}
        </Texto>
      </View>
    </View>
  );
}
