from typing import Any, Union, Callable, overload

import binaryninja
from binaryninja import (
	LowLevelILOperation,
	MediumLevelILInstruction, MediumLevelILOperation,
	HighLevelILOperation,
	ILInstructionType, ILSourceLocation
)


def strip_il_instr_extensions(
	expr: binaryninja.ILInstructionType,
) -> binaryninja.ILInstructionType:
	match expr:
		case binaryninja.LowLevelILInstruction():
			extensions = (LowLevelILOperation.LLIL_ZX, LowLevelILOperation.LLIL_SX)
		case binaryninja.MediumLevelILInstruction():
			extensions = (MediumLevelILOperation.MLIL_ZX, MediumLevelILOperation.MLIL_SX)
		case binaryninja.HighLevelILInstruction():
			extensions = (HighLevelILOperation.HLIL_ZX, HighLevelILOperation.HLIL_SX)
		case _:
			raise TypeError(f"Only ILInstructionType is supported, got {type(expr).__qualname__}")

	while expr.operation in extensions:
		expr = expr.src
	return expr


class ParsingResult:
	def __init__(self, instr: ILInstructionType) -> None:
		assert isinstance(instr, MediumLevelILInstruction), (
			f"Must be used with MediumLevelILInstruction type, got {type(instr).__qualname__}"
		)
		self.raw_instr: ILInstructionType = instr

	@staticmethod
	def parse(instr: ILInstructionType) -> Any:
		raise NotImplementedError


class MlilLoadParsingResult(ParsingResult):
	def __init__(self, instr: MediumLevelILInstruction) -> None:
		super().__init__(instr)

		self._base_address: Any = None
		self._addend: Any = None

	@property
	def base_address(self) -> MediumLevelILInstruction:
		if self._base_address is not None:
			return self._base_address

		address_expr: MediumLevelILInstruction = self.raw_instr.src
		match address_expr.operation:
			case MediumLevelILOperation.MLIL_ADD:
				self._base_address = address_expr.left
			case MediumLevelILOperation.MLIL_CONST_PTR:
				self._base_address = address_expr
			case MediumLevelILOperation.MLIL_VAR:
				self._base_address = address_expr
			case _:
				raise NotImplementedError(
					f"Got {address_expr.operation} when parsing load instruction"
				)
		return self._base_address

	@property
	def addend(self) -> MediumLevelILInstruction | None:
		if self._addend is not None:
			return self._addend

		address_expr: MediumLevelILInstruction = self.raw_instr.src
		match address_expr.operation:
			case MediumLevelILOperation.MLIL_ADD:
				return address_expr.right
			case _:
				binaryninja.log_debug(
					f"Got {address_expr.operation} when parsing load instruction", "AnalysisHelper"
				)
				return None

	@property
	def size(self) -> int:
		return self.raw_instr.size



ILLabelType = binaryninja.LowLevelILLabel | binaryninja.MediumLevelILLabel | binaryninja.HighLevelILLabel

class ILLabelResolver:
	def __init__(self, il_type: type[binaryninja.ILFunctionType]) -> None:
		self._labels: dict[binaryninja.InstructionIndex, ILLabelType] = dict()
		self._create_label: Callable = self.make_labeler_of_il_type(il_type)

	@staticmethod
	def make_labeler_of_il_type(il_type: type[binaryninja.ILFunctionType]) -> Callable[[], ILLabelType]:
		match il_type:
			case binaryninja.LowLevelILFunction:
				return lambda: binaryninja.LowLevelILLabel()
			case binaryninja.MediumLevelILFunction:
				return lambda: binaryninja.MediumLevelILLabel()
			case binaryninja.HighLevelILFunction:
				return lambda: binaryninja.HighLevelILLabel()
			case _:
				raise TypeError(f"Expected one of il function types, got: {il_type.__qualname__}")

	@overload
	def resolve(self, instruction_index: binaryninja.InstructionIndex) -> ILLabelType: ...

	@overload
	def resolve(self, instruction: binaryninja.ILInstructionType) -> ILLabelType: ...

	def resolve(self, obj: binaryninja.InstructionIndex | binaryninja.ILInstructionType) -> ILLabelType:
		instruction_index = obj if isinstance(obj, binaryninja.function.InstructionIndex) else obj.instr_index
		
		if instruction_index in self._labels:
			return self._labels[instruction_index]

		label = self._create_label()
		self._labels[instruction_index] = label
		return label



class ILInstructionReplacer:
	def __init__(self, context: binaryninja.AnalysisContext, il_function: binaryninja.ILFunctionType) -> None:
		self._il_function: binaryninja.ILFunctionType = il_function
		self._context: binaryninja.AnalysisContext = context
		self._resolver: ILLabelResolver = ILLabelResolver(type(il_function))
		# self._labels: dict[binaryninja.InstructionIndex, ILLabelType] = dict()
		self._data: dict[binaryninja.InstructionIndex, Callable[[binaryninja.ILFunctionType], binaryninja.ILInsturctionType]] = dict()
		self._logger = binaryninja.Logger(0, f"AnalysisToolkit.{self.__class__.__name__}")

	@property
	def resolver(self) -> Any:
		return self._resolver

	def add(self, old_instr: binaryninja.ILInstructionType, data: binaryninja.ILInstructionType | Any) -> None:
		match self._il_function:
			case binaryninja.LowLevelILFunction():
				assert isinstance(old_instr, binaryninja.LowLevelILInstruction)
			case binaryninja.MediumLevelILFunction():
				assert isinstance(old_instr, binaryninja.MediumLevelILInstruction)
			case binaryninja.HighLevelILFunction():
				assert isinstance(old_instr, binaryninja.HighLevelILFunction)
			case _:
				raise "WTF"

		if old_instr.instr_index in self._data:
			raise ValueError(f"Instruction {old_instr!r} already in queue for replacement")
			
		self._data[old_instr.instr_index] = data

	@classmethod
	def for_llil(cls, context: binaryninja.AnalysisContext) -> "ILInstructionReplacer":
		return cls(context, context.llil)

	@classmethod
	def for_mlil(cls, context: binaryninja.AnalysisContext) -> "ILInstructionReplacer":
		return cls(context, context.mlil)
	
	@classmethod
	def for_hlil(cls, context: binaryninja.AnalysisContext) -> "ILInstructionReplacer":
		return cls(context, context.hlil)

	def rebuild(self, finalize: bool = True) -> binaryninja.ILFunctionType:
		il_function: binaryninja.ILFunctionType 
		match self._il_function:
			case binaryninja.LowLevelILFunction():
				il_function = self._rebuild_llil()
			case binaryninja.MediumLevelILFunction():
				il_function = self._rebuild_mlil()
			case binaryninja.HighLevelILFunction():
				il_function = self._rebuild_hlil()
			
		if finalize:
			il_function.finalize()
			il_function.generate_ssa_form()

		return il_function

	def _rebuild_llil(self) -> binaryninja.LowLevelILFunction:
		raise NotImplementedError

	def _rebuild_mlil(self) -> binaryninja.MediumLevelILFunction:
		new_mlil = binaryninja.MediumLevelILFunction(self._il_function.arch, low_level_il=self._context.llil)
		new_mlil.prepare_to_copy_function(self._il_function)
		
		for old_block in self._il_function.basic_blocks:
			new_mlil.prepare_to_copy_block(old_block)
			new_mlil.mark_label(self.resolver.resolve(old_block.start))

			for old_instr in old_block:
				new_mlil.set_current_address(old_instr.address, old_block.arch)
				if old_instr.instr_index in self._data:
					substitute = self._data[old_instr.instr_index](new_mlil)
					new_mlil.append(substitute, ILSourceLocation.from_instruction(old_instr))
					self._logger.log_debug(f"Replaced {old_instr!r} ({old_instr.instr_index}) with {new_mlil.get_expr(substitute)!r}")
				else:
					new_mlil.append(old_instr.copy_to(new_mlil), ILSourceLocation.from_instruction(old_instr))

		return new_mlil

	def _rebuild_hlil(self) -> binaryninja.HighLevelILFunction:
		raise NotImplementedError
	
	@staticmethod
	def il_function_of_type_from_context(context: binaryninja.AnalysisContext, il_function_type: type[binaryninja.ILFunctionType]) -> binaryninja.ILFunctionType:
		match il_function_type:
			case binaryninja.LowLevelILFunction:
				return context.llil
			case binaryninja.MediumLevelILFunction:
				return context.mlil
			case binaryninja.HighLevelILFunction:
				return context.hlil
			case _:
				raise TypeError(f"Unsupported ILFunction type: {il_function_type.__qualname__}")