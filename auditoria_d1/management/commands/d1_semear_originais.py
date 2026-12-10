# -*- coding: utf-8 -*-
"""Preenche vendas_valores_originais para as vendas já auditadas antes da captura existir (10/12/2026).

Sem isso, a primeira captura (salvar, cruzamento ou Exportar) dessas vendas gravaria o valor que o VivoGo já
recebeu do Exportar — e a captura nunca é sobrescrita. Para cada verificação DIVERGENTE/CONTESTADA sem captura:
  receita de antes = a primeira receita registrada no histórico (SALVAR / cruzamento / PLANILHA), senão a
                     receita_original da verificação, senão a atual;
  venda ainda não importada (receita atual = a de antes) → copia os valores atuais (fonte LEGADO);
  venda já importada → receita de antes, Valor Plano desfeito da conta do Exportar antigo (valores corrigidos) e
                     status desconhecidos (NULL) (fonte LEGADO_RECONSTRUIDO).
Também devolve à verificacao_vendas.receita_original a receita de antes, quando ela foi regravada com o valor já
alterado (evento ORIGINAL no histórico, com o valor anterior).

Sem --aplicar só mostra o que faria.
"""
import json

from django.core.management.base import BaseCommand

from auditoria_d1 import mysql as db
from auditoria_d1.importacao_vivogo import CORRIGE_VALOR

EVENTOS = ("SALVAR", "CRUZAMENTO_SVA", "CRUZAMENTO_FIXA", "PLANILHA")
LOTE = 500


def _f(x):
    return None if x is None else float(x)


def _plano_reconstruido(vp, va, rec, receita):
    if vp is None or rec is None:
        return vp
    if va and abs(vp - va - rec) < 0.01:
        return va + receita
    return receita if abs(vp - rec) < 0.01 else vp


class Command(BaseCommand):
    help = "Preenche vendas_valores_originais para vendas já auditadas (sem --aplicar só simula)."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true")
        parser.add_argument("--backup", help="arquivo JSON com a receita_original que for trocada")

    def handle(self, *args, aplicar=False, backup=None, **kw):
        ver = db.consultar("""SELECT v.id_servico, v.pdv, v.data_venda, v.status, v.correcao_vivogo, v.receita_original
                              FROM verificacao_vendas v LEFT JOIN vendas_valores_originais o ON o.id_servico = v.id_servico
                              WHERE v.status IN ('DIVERGENTE', 'CONTESTADA') AND o.id_servico IS NULL""")
        atuais, primeira = {}, {}
        for n in range(0, len(ver), LOTE):
            lote = ver[n:n + LOTE]
            pares = sorted({(v["pdv"], v["data_venda"]) for v in lote})
            ids = [v["id_servico"] for v in lote]
            for r in db.consultar(f"""SELECT `ID_do_serviço` AS id, `Receita` AS rec, `Valor_do_plano_novo` AS vp,
                                             `Valor_do_plano_antigo` AS va, `Status_BKO` AS bko,
                                             `Zerar_remuneração` AS zerar, `Status_do_Serviço` AS ss
                                      FROM vendas_servicos
                                      WHERE (`PDV`, `data_da_venda`) IN ({', '.join(['(%s, %s)'] * len(pares))})
                                        AND `ID_do_serviço` IN ({', '.join(['%s'] * len(ids))})""",
                                  [x for p in pares for x in p] + ids):
                atuais[r["id"]] = r
            for l in db.consultar(f"""SELECT id_servico, dados FROM verificacao_vendas_log
                                      WHERE id_servico IN ({', '.join(['%s'] * len(ids))})
                                        AND evento IN ({', '.join(['%s'] * len(EVENTOS))}) ORDER BY em, id""",
                                  ids + list(EVENTOS)):
                if l["id_servico"] in primeira or not l["dados"]:
                    continue
                try:
                    d = json.loads(l["dados"])
                except ValueError:
                    continue
                rec = d.get("receita_original", d.get("receita"))
                if rec not in (None, ""):
                    try:
                        primeira[l["id_servico"]] = float(rec)
                    except (TypeError, ValueError):
                        pass

        agora = db.agora_local()
        linhas, trocas, cont = [], [], {"LEGADO": 0, "LEGADO_RECONSTRUIDO": 0, "sem_origem": 0}
        for v in ver:
            a = atuais.get(v["id_servico"])
            if not a:
                cont["sem_origem"] += 1
                continue
            rec_atual = _f(a["rec"])
            antes = next(x for x in (primeira.get(v["id_servico"]), _f(v["receita_original"]), rec_atual, 0.0) if x is not None)
            if rec_atual is None or abs(rec_atual - antes) < 0.009:
                linhas.append([v["id_servico"], a["rec"], a["vp"], a["va"], (a["bko"] or None) and a["bko"][:60],
                               (a["zerar"] or None) and str(a["zerar"])[:10], (a["ss"] or None) and a["ss"][:60], "LEGADO", agora])
                cont["LEGADO"] += 1
            else:
                vp = _f(a["vp"])
                if v["correcao_vivogo"] in CORRIGE_VALOR:
                    vp = _plano_reconstruido(vp, _f(a["va"]), rec_atual, antes)
                linhas.append([v["id_servico"], round(antes, 2), None if vp is None else round(vp, 2), a["va"],
                               None, None, None, "LEGADO_RECONSTRUIDO", agora])
                cont["LEGADO_RECONSTRUIDO"] += 1
            ro = _f(v["receita_original"])
            if ro is None or abs(ro - antes) >= 0.009:
                trocas.append({"id_servico": v["id_servico"], "de": ro, "para": round(antes, 2)})

        self.stdout.write(f"verificações sem captura: {len(ver)} · {cont} · receita_original a corrigir: {len(trocas)}")
        if not aplicar:
            self.stdout.write("Simulação: nada gravado (use --aplicar).")
            return
        if backup:
            with open(backup, "w", encoding="utf-8") as fh:
                json.dump(trocas, fh, ensure_ascii=False, indent=1)
        with db.cursor() as cur:
            for n in range(0, len(linhas), LOTE):
                cur.executemany("""INSERT IGNORE INTO vendas_valores_originais (id_servico, receita, valor_plano,
                                   valor_plano_antigo, status_bko, zerar_remuneracao, status_servico, fonte, capturado_em)
                                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""", linhas[n:n + LOTE])
            for t in trocas:
                cur.execute("UPDATE verificacao_vendas SET receita_original = %s WHERE id_servico = %s", [t["para"], t["id_servico"]])
            cur.executemany("INSERT INTO verificacao_vendas_log (id_servico, evento, dados, usuario, em) VALUES (%s, 'ORIGINAL', %s, %s, %s)",
                            [[t["id_servico"], json.dumps({"receita_original_de": t["de"], "para": t["para"]}),
                              "Semear valores originais", agora] for t in trocas])
        self.stdout.write(self.style.SUCCESS(f"Gravado: {len(linhas)} capturas, {len(trocas)} receita_original corrigidas."))
